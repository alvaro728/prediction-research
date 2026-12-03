import datetime as dt
import time

from recorder import record_15m as r


class FakeKalshi:
    def __init__(self, closes):
        self.closes = closes

    def markets(self, series_ticker=None, **_):
        for i, c in enumerate(self.closes):
            ts = dt.datetime.fromtimestamp(c, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            yield {"ticker": f"{series_ticker}-{i}", "close_time": ts}


def test_current_markets_skips_closed_and_previous_window():
    now = time.time()
    k = FakeKalshi([now - 5, now + 300, now + 1200])
    mk = r.current_markets(k, ["BTC"])
    assert list(mk) == ["KXBTC15M-1"]
    # after recording the window closing at now+300, the next pick is now+1200
    mk = r.current_markets(k, ["BTC"], after=now + 300)
    assert list(mk) == ["KXBTC15M-2"]
