"""Bounded anonymous Polymarket capture. Run with python -m polymarket.public_api."""

import argparse
from decimal import Decimal
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import time

import requests
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from marketdata.export_e1 import reject_constant
from polymarket.public_export import Capture, decode_list


GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
WS = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
BODY_LIMIT = 512 * 1024
HTTP_LIMIT = 40
FRAME_LIMIT = 24
WS_LIMIT = 2 * 1024 * 1024
PACE = 0.3
ELECTION = "will-donald-trump-win-the-2024-us-presidential-election"


def decode(body):
    return json.loads(body, parse_float=Decimal, parse_constant=reject_constant)


def retry_delay(header, now):
    if not header:
        return 1.0
    if re.fullmatch(r"[0-9]{1,10}", header):
        return float(header)
    try:
        return max(0.0, parsedate_to_datetime(header).timestamp() - now)
    except (TypeError, ValueError, OverflowError):
        return None


class PublicAPI:
    def __init__(self, session, capture):
        self.session = session
        self.capture = capture
        self.last_started = float("-inf")
        self.attempts = 0
        self.cooldowns = {}

    def get(self, sample, host, path, params=None):
        for attempt in range(2):
            if self.attempts >= HTTP_LIMIT:
                self.capture.issue(sample, "http_request_budget")
                return None, None
            wait = self.cooldowns.get(host, 0) - time.monotonic()
            if wait > 5:
                self.capture.issue(sample, "rate_limit_cooldown")
                return None, None
            time.sleep(max(wait, self.last_started + PACE - time.monotonic(), 0))
            self.last_started = time.monotonic()
            self.attempts += 1
            body = bytearray()
            status, error, delay = None, None, None
            try:
                with self.session.get(host + path, params=params, timeout=(5, 5),
                                      allow_redirects=False, stream=True) as response:
                    status = response.status_code
                    for chunk in response.iter_content(8192):
                        body.extend(chunk[:BODY_LIMIT - len(body)])
                        if len(body) == BODY_LIMIT or time.monotonic() - self.last_started > 10:
                            error = "body_or_time_budget"
                            break
                    if status == 429:
                        delay = retry_delay(response.headers.get("Retry-After"), time.time())
                        self.cooldowns[host] = time.monotonic() + (
                            float("inf") if delay is None or delay > 5 else delay
                        )
            except requests.RequestException as exc:
                error = type(exc).__name__
            received = time.time_ns()
            elapsed = round((time.monotonic() - self.last_started) * 1000)
            payload = None
            if error is None and status == 200:
                try:
                    payload = decode(body)
                except ValueError:
                    error = "malformed_json"
            error = error or (f"http_{status}" if status != 200 else None)
            frame = self.capture.raw(sample, host + path, params, bytes(body), received,
                                     status=status, error=error, elapsed_ms=elapsed,
                                     retry_after_seconds=delay)
            if status == 429 and delay is not None and delay <= 5 and attempt == 0:
                continue
            if error:
                self.capture.issue(sample, error)
            return frame, payload
        raise AssertionError("bounded retry must return")

    def pages(self, sample, host, path, params, limit, max_pages):
        gamma = host == GAMMA
        key = "after_cursor" if gamma else "cursor"
        seen = set()
        rows = []
        page_count = 0
        reason = "page_budget"
        query = {**params, "limit": limit}
        for _ in range(max_pages):
            frame, payload = self.get(sample, host, path, query)
            if frame is None or payload is None:
                reason = "request_failed"
                break
            page_count += 1
            data = payload.get("markets" if gamma else "data") if isinstance(payload, dict) else None
            page = payload if gamma else (payload.get("pagination") if isinstance(payload, dict) else None)
            if not isinstance(data, list) or not isinstance(page, dict):
                self.capture.issue(sample, "invalid_page", frame)
                reason = "invalid_page"
                break
            rows.extend((frame, index, record) for index, record in enumerate(data))
            cursor = page.get("next_cursor")
            if ((cursor is not None and (not isinstance(cursor, str) or not cursor))
                    or (not gamma and page.get("has_more") is not (cursor is not None))):
                self.capture.issue(sample, "inconsistent_cursor", frame)
                reason = "inconsistent_cursor"
                break
            if cursor is None:
                reason = "end_of_feed"
                break
            if cursor in seen:
                self.capture.issue(sample, "repeated_cursor", frame)
                reason = "repeated_cursor"
                break
            seen.add(cursor)
            query = {**params, key: cursor}
            if gamma:
                query["limit"] = limit
        self.capture.samples[sample] = {"pages": page_count, "returned_rows": len(rows), "stop": reason}
        return rows


def websocket_sample(capture, condition, tokens, seconds):
    if seconds == 0:
        return
    sample = "websocket"
    connection = f"{capture.run_id}:ws"
    frames, total = 0, 0
    started = time.monotonic()
    observed = set()
    stop = "frame_budget"
    try:
        with connect(WS, open_timeout=6, close_timeout=1, max_size=BODY_LIMIT, max_queue=8,
                     ping_interval=None) as ws:
            ws.send(json.dumps({"assets_ids": tokens, "type": "market"}))
            deadline = time.monotonic() + seconds
            next_ping = time.monotonic() + 9
            while frames < FRAME_LIMIT:
                now = time.monotonic()
                if now >= deadline:
                    stop = "duration_budget"
                    break
                if now >= next_ping:
                    ws.send("PING")
                    next_ping = now + 9
                try:
                    body = ws.recv(timeout=max(0, min(deadline, next_ping) - now), decode=False)
                except TimeoutError:
                    continue
                received = time.time_ns()
                frames += 1
                total += len(body)
                error = "byte_budget" if total > WS_LIMIT else None
                if error:
                    body = body[:max(0, WS_LIMIT - total + len(body))]
                frame = capture.raw(sample, WS, {"assets_ids": tokens}, body, received, error=error)
                if error:
                    capture.issue(sample, error, frame)
                    stop = error
                    break
                if body == b"PONG":
                    continue
                try:
                    payload = decode(body)
                except ValueError:
                    capture.issue(sample, "malformed_json", frame)
                    continue
                events = payload if isinstance(payload, list) else [payload]
                for index, event in enumerate(events):
                    capture.ws_event(frame, event, condition, tokens, connection, observed, row_index=index)
    except (OSError, WebSocketException) as exc:
        stop = type(exc).__name__
        capture.issue(sample, stop)
    missing = sorted(set(tokens) - observed)
    if missing:
        capture.issue(sample, "missing_initial_snapshot")
    capture.samples[sample] = {
        "frames": frames, "stop": stop, "missing_initial_snapshots": missing,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def collect(api, args):
    capture = api.capture

    def feed(sample, kind, path, filters, **context):
        rows = api.pages(sample, DATA, "/v2/" + path, filters, args.limit, args.pages)
        for frame, index, record in rows:
            capture.add(kind, frame, record, row_index=index, **context)
        return rows

    def single(sample, host, path, params=None):
        frame, payload = api.get(sample, host, path, params)
        capture.samples[sample] = {"stop": "response" if payload is not None else "request_failed"}
        return frame, payload

    def market_by_slug(sample, slug):
        frame, market = single(sample, GAMMA, "/markets/slug/" + slug)
        if market is not None:
            capture.add("markets", frame, market)
        return market if isinstance(market, dict) else {}

    discovered = api.pages("discovery", GAMMA, "/markets/keyset",
                           {"closed": "false", "liquidity_num_min": 10000},
                           args.limit, args.pages)
    for frame, index, market in discovered:
        capture.add("markets", frame, market, row_index=index)
    now = int(time.time())
    live = market_by_slug("selected_market", args.slug) if args.slug else next((
        market for _, _, market in discovered
        if isinstance(market, dict) and market.get("acceptingOrders") and market.get("conditionId")
        and market.get("clobTokenIds")
    ), {})
    closed = market_by_slug("closed_market", args.closed_slug)
    closed_context = market_context(closed)
    live_context = market_context(live)
    if live_context:
        condition, token, market_id, _ = live_context
        prices = {"token_id": token, "start": now - 1800, "end": now, "bucket_seconds": 60}
        feed("recent_prices", "prices", "prices-history", prices, condition=condition, token=token)
        trades = feed("market_trades", "trades", "trades", {"condition": condition, "taker_only": "true"})
        if market_id and market_id.isdecimal():
            frame, tags = single("market_tags", GAMMA, f"/markets/{market_id}/tags")
            if isinstance(tags, list):
                for index, tag in enumerate(tags):
                    capture.add("tags", frame, tag, condition=condition, row_index=index)
            elif tags is not None:
                capture.issue("market_tags", "invalid_tags_shape", frame)
        for sample, path, kind, params in (
            ("rest_book", "/book", "books", {"token_id": token}),
            ("fee_rate", "/fee-rate", "fees", {"token_id": token}),
            ("market_info", f"/clob-markets/{condition}", "fees", None),
        ):
            frame, payload = single(sample, CLOB, path, params)
            if payload is not None:
                capture.add(kind, frame, payload, condition=condition,
                            token=token if sample != "market_info" else None)
        wallet = args.wallet or next((
            row["proxy_wallet"] for _, _, row in trades
            if isinstance(row, dict) and valid_wallet(row.get("proxy_wallet"))
        ), None)
        if wallet:
            wallet_context = {"wallet_from_recent_trade": not bool(args.wallet), "wallet": wallet}
            feed("wallet_activity", "activity", "activity",
                 {"user": wallet, "start": now - 7 * 86400, "end": now}, **wallet_context)
            feed("wallet_positions", "positions", "positions", {"user": wallet}, **wallet_context)
        else:
            capture.issue("wallet", "no_wallet_in_sample")
        websocket_sample(capture, condition, [token], args.ws_seconds)
    else:
        capture.issue("selected_market", "no_market_with_valid_token")

    if closed_context:
        condition, token, _, outcome_count = closed_context
        frame, payload = single("resolution", DATA, "/v2/resolutions", {"condition": condition})
        resolutions = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(resolutions, list) and resolutions:
            for index, resolution in enumerate(resolutions):
                capture.add("resolutions", frame, resolution, condition=condition, row_index=index,
                            outcome_count=outcome_count)
        elif payload is not None:
            capture.issue("resolution", "no_resolution_rows", frame)
        feed("closed_market_trades", "trades", "trades", {"condition": condition, "taker_only": "true"})
        end = args.history_end
        for sample, grain in (("historical_fine", 60), ("historical_coarse", 43200)):
            feed(sample, "prices", "prices-history",
                 {"token_id": token, "start": end - 172800, "end": end, "bucket_seconds": grain},
                 condition=condition, token=token)
    else:
        capture.issue("closed_market", "no_market_with_valid_token")


def market_context(market):
    condition = market.get("conditionId")
    if not isinstance(condition, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", condition):
        return None
    try:
        tokens = decode_list(market.get("clobTokenIds"))
    except (TypeError, ValueError):
        return None
    if not tokens or not isinstance(tokens[0], str) or not tokens[0].isascii() or not tokens[0].isdecimal():
        return None
    return condition.lower(), tokens[0], str(market.get("id", "")), len(tokens)


def valid_wallet(value):
    return isinstance(value, str) and bool(re.fullmatch(r"0x[0-9a-fA-F]{40}", value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for the capture")
    parser.add_argument("--slug", help="open market override")
    parser.add_argument("--closed-slug", default=ELECTION)
    parser.add_argument("--wallet", help="public wallet override, defaults to one from the trade sample")
    parser.add_argument("--limit", type=int, choices=range(1, 11), default=5)
    parser.add_argument("--pages", type=int, choices=range(1, 4), default=2)
    parser.add_argument("--ws-seconds", type=int, choices=range(21), default=12)
    parser.add_argument("--history-end", type=int, default=1730937600,
                        help="exclusive UTC epoch seconds for the closed-market 48-hour sample")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("--out must be a new directory")
    for slug in (args.slug, args.closed_slug):
        if slug and not re.fullmatch("[a-zA-Z0-9_-]{1,250}", slug):
            parser.error("invalid market slug")
    if args.wallet and not valid_wallet(args.wallet):
        parser.error("invalid public wallet address")
    if args.history_end < 172800:
        parser.error("--history-end must be at least 172800")
    capture = Capture()
    with requests.Session() as session:
        session.trust_env = False
        session.headers["User-Agent"] = "prediction-research/0.1 (public market data)"
        collect(PublicAPI(session, capture), args)
    capture.write(args.out)
    print(args.out / "manifest.json")
    return 1 if not capture.observations else 0


if __name__ == "__main__":
    raise SystemExit(main())
