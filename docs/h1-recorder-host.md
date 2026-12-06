# H1 recorder on an always-on host

The H1 test needs the order book every second for the last two minutes of each 15-minute crypto window, for 500 or more windows (Gate 1 is 20 December 2026, Gate 2 is 3 January 2027). A GitHub Actions cron is not a clock you can trust inside a two-minute window, and a sleeping laptop misses the slot. The recorder rechecks the wall clock after a suspend and does not burst to catch up, so those seconds stay gaps.

Run it on a small VPS, or on a Fly.io-style machine that is not allowed to stop. This page is the deploy guide. No host was provisioned from this repository, and the image does not place orders or move money.

## What the process does

Public REST is enough to start. It does not wait on Hugo's read-only Kalshi key (expected around 13 December 2026).

```bash
python -m recorder.record_15m --coins BTC,ETH,SOL --out /data --pre 120 --books auto --depth 50
```

- For the last 120 seconds of each window, one book per second per coin. BTC, ETH, and SOL are requested together, so one slow reply does not push the other coins out of that second.
- `--books auto` uses the order-book WebSocket when a read-only key is in the environment. With no key, or if the key cannot be read, it stays on the public order book. A second that has no WebSocket snapshot yet is filled from REST. `--books rest` forces the public book. `--mode ws` is still the separate full stream (order-book deltas plus the CF Benchmarks index) and still needs the key.
- Coinbase and Kraken mids are the live spot proxy. After close, the public Kalshi live series for that event is clipped to the minutes around close and saved as `kind: index`. That series is the chart Kalshi shows. It is not the raw RTI.
- `status.json` in the output directory is rewritten about every 15 seconds. Docker uses it as a health check. It contains no key material.
- Analysis stays off the host: `python -m recorder.analyze /path/to/jsonl` and `python -m recorder.quality /path/to/jsonl`. The verdict includes `no_ask_share`, the fraction of evaluated seconds where the leading side had no ask. Those seconds cannot be bought at any size. The kill rule is unchanged.

`--depth` is the number of best price levels, not contracts. The default in the library is 10. The host command uses 50 so a 100-contract walk is less likely to be cut off. Raw JSONL stays out of git.

## Docker on a VPS

From a checkout of this repo, on the machine that will run it:

```bash
docker build -t h1-recorder .
docker run -d --name h1-recorder --restart unless-stopped \
  -v h1-data:/data \
  --env-file /etc/prediction-research/recorder.env \
  h1-recorder
```

The env file can be empty until the key exists. See `deploy/recorder.env.example`. Do not bake a PEM into the image, and do not commit the env file.

```bash
docker inspect --format '{{.State.Health.Status}}' h1-recorder
docker logs -f h1-recorder
```

Copy a day's JSONL off the volume when you want to run the kill-rule analysis. A few coins at depth 50 is on the order of a couple of hundred megabytes a day. Watch the disk.

Without Docker, the same command under systemd is `deploy/h1-recorder.service`. Create a `recorder` user, a virtualenv, and `/var/lib/prediction-research/h1`. `EnvironmentFile` points at the env file outside the repo.

## Fly.io-style host

`deploy/fly.toml.example` is a sketch: one shared-cpu machine, 256 MB, a volume mounted at `/data`, and no public HTTP service. It is not named `fly.toml`, and this repo has not run `fly launch`, `fly deploy`, or created an app or a volume.

If you provision one later:

- Leave auto-stop off. `min_machines_running` must stay at 1. A machine that stops between windows misses the next close.
- Put `KALSHI_KEY_ID` and `KALSHI_PRIVATE_KEY` in secrets when the key arrives, or mount the PEM and set `KALSHI_PRIVATE_KEY_PATH`. Prefer `KALSHI_MARKET_DATA_KEY_ID` and `KALSHI_MARKET_DATA_PRIVATE_KEY_PATH` when the key is market-data only. Restart the process after the secret is in place. The key is read at startup.
- Do not give this process a key that can trade. The client code has no order methods, but the key itself might.

## When the key arrives

Restart with the env file filled in. `--books auto` switches the 1-second samples to the WebSocket and keeps REST as the fallback for any second that has no snapshot. To record Kalshi's own CF Benchmarks RTI and the running 60-second average, run `--mode ws` instead of, not in addition to, the REST loop. One process, one output directory.

Gate 1 still needs the recorder running. The public path is the one that can run before the key exists.
