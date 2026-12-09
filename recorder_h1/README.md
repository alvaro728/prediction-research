# H1 recorder on the collector host

The process is Hugo's public REST recorder at commit `9298767`
(`codex/kalshi-market-data-collector`, merged on main). `recorder/record_15m.py`
is not modified. `run_h1_box.py` wraps it.

Verified on the workbench, before this host packaging, over two full windows
with four coins: 120/120 book slots, all four settlements, and zero HTTP 429s.
Command:

```text
--mode rest --coins BTC,ETH,SOL,XRP --pre 120 --depth 20 --settlement-timeout 300
```

## What the wrapper adds

1. One Kalshi budget for the whole host, in `limiter.py`. Request starts are at
   least 0.15s apart (about 6.6 req/s). A 429 sets a global cooldown of 2s,
   doubling up to 30s, cleared in multiplier by the next success. H13 and the
   scanner take slots from the same file when `PR_RATE_BUDGET=1`. In the last
   120 seconds of each UTC quarter-hour, and for 20 seconds after the boundary,
   H1 is uncapped apart from the 0.15s spacing, and every other role is limited
   to one request per second. H13 still takes its scheduled top-of-book poll
   in that window (skipping it would fail F5) and does not take full books.
   That matches `--pre 120`: four coins need about four book requests in each
   of those seconds.
2. About 8 seconds after each close, one `index_series` record per event from
   `GET /live_data/events/{event}?range=15min` (the official 1-second index
   series Kalshi charts).
3. `status.json` rewritten every 30 seconds (pid, limiter counters).

Coinbase and Kraken spot reads are not Kalshi calls. They are about 90% of
the ~650 MB/day the workbench measured. `deploy/rotate.sh` gzips a sealed UTC
day; it does not drop the spot proxy.

Log lines from this wrapper are prefixed in America/New_York. The JSONL
`recv_ts` / `recv_utc` fields stay UTC.

Keys are stripped before launch (`KALSHI_KEY_ID`, `KALSHI_PRIVATE_KEY_PATH`,
`KALSHI_BASE`). REST mode does not sign.

## Run

Under systemd the unit is `pr-h1-recorder.service`, which runs
`supervise_h1.sh`. The script restarts the recorder on any exit (5s, 10s, ...
and 120s after more than five exits inside a minute). systemd restarts the
supervisor if the shell itself dies.

Paths come from the environment (`H1_OUT`, `H1_LOG`, `PR_REPO`, `H1_PYTHON`,
`H1_COINS`). Defaults match the host layout in `deploy/README.md`.

Check a capture from the repo root (this checkout contains `recorder.quality`
from the same commit):

```bash
/opt/prediction-research/.venv/bin/python -m recorder.quality /var/lib/prediction-research/data/h1
```

`quality` reads `.jsonl` and `.jsonl.gz`, so a day that `deploy/rotate.sh` has
compressed still counts.

A suspended VM (snapshot or fork) freezes the process. On wake the recorder's
`wait_until` rechecks the wall clock, rediscovers markets, and does not burst
to catch up.
