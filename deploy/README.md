# Collector host

One command turns a fresh Ubuntu or Debian machine into the always-on Prediction Research collector. It does not place orders, and it does not read or write a Kalshi trading key. The H1 process strips `KALSHI_KEY_ID`, `KALSHI_PRIVATE_KEY_PATH`, and `KALSHI_BASE` before it starts.

Tested target: Ubuntu 24.04 or 22.04, Debian with systemd, arm64 or x86_64. The shapes this was written for:

| Host | Arch | RAM | Notes |
|---|---|---|---|
| Oracle Cloud Always Free VM.Standard.A1.Flex | aarch64 | 12 GB (2 OCPU) | Stay inside the Always Free shape. See below. |
| Oracle Cloud Always Free VM.Standard.E2.1.Micro | x86_64 | 1 GB | Swap is added. Leave the scanner off. |
| DigitalOcean $6 droplet | x86_64 | 1 GB | Same as the Micro. No Oracle idle reclaim. |
| Any other Linux box | either | 1 GB or more | Same bootstrap. |

## From a fresh VM to a running host

Open only TCP 22 inbound. The collectors make outbound HTTPS and nothing listens for market data.

```bash
sudo apt-get update
sudo apt-get install -y git
git clone https://github.com/alvaro728/prediction-research.git
cd prediction-research
git checkout deploy-collector-host    # until this branch is merged
sudo deploy/bootstrap.sh
```

Bootstrap is idempotent. Run it again after `git pull`. On a machine that reports under 2 GB of RAM it adds a 2 GB swapfile. It installs Python 3.12 (the distro package, the deadsnakes PPA on Ubuntu, or a uv-managed CPython if the distro has neither), git, chrony, and rclone. It creates the `pr` user, clones the checkout to `/opt/prediction-research`, builds `.venv`, and enables the units below. The system timezone is UTC. Log lines from the collectors are America/New_York. JSONL timestamps stay UTC.

Then, only on the host:

```bash
sudo systemctl status pr-h1-recorder pr-h13-collector pr-clock-check.timer pr-health.timer
sudo -u pr rclone config          # s3: or gdrive:; config lands in /var/lib/prediction-research/.config/rclone/
sudoedit /etc/prediction-research/backup.env
sudo systemctl start pr-backup.service
```

`backup.env` is mode 640, group `pr`, and is not in git. `deploy/env/backup.env.example` shows the keys. A suggested remote is `s3:prediction-research-backup/host1` or `gdrive:prediction-research/host1`. Leave `BACKUP_REMOTE` empty and the daily timer exits 0 until you fill it.

Optional summary branch (gzipped health JSON only, never raw captures): create a deploy key on the host, mode 600, owned by `pr`, outside the checkout (`/var/lib/prediction-research/keys/status-deploy`). Set `STATUS_GIT_PUSH=1`, `STATUS_GIT_REMOTE`, and `STATUS_DEPLOY_KEY` in `backup.env`. The script pushes branch `data/collector-status`.

## What runs

| Unit | Role | Enabled |
|---|---|---|
| `pr-h1-recorder.service` | H1 15-minute crypto recorder | yes |
| `pr-h13-collector.service` | H13 top-of-book and qualified full books | yes |
| `pr-scanner-watch.service` | H4/H5 watch, 60s cadence, 48h | no, start on demand |
| `pr-clock-check.timer` | chrony offset every 5 min, fail if over 50 ms | yes |
| `pr-health.timer` | status JSON every 15 min | yes |
| `pr-rotate.timer` | gzip sealed UTC days at 00:15 UTC | yes |
| `pr-backup.timer` | rclone copy at 00:45 UTC | yes |

`Restart=always` and `StartLimitIntervalSec=0` on the H1 and H13 units, with `RestartSec=5`, so a crash does not give up. MemoryMax is 350M for H1 and 300M for H13 so a 1 GB host still has room for the OS. The scanner uses `Restart=on-failure`: a crash restarts, and a finished 48-hour watch stays stopped.

The repo also contains `prediction-collector.service` for the SQLite market-data collector. This bootstrap does not enable it. Running it beside H1 would spend the same unauthenticated Kalshi budget.

### H1 recorder

`pr-h1-recorder` runs `recorder_h1/supervise_h1.sh`, which runs `recorder_h1/run_h1_box.py`. The recorder code is `recorder/record_15m.py` from commit `9298767` (merged, not edited by this host packaging). The wrapper was checked on the workbench over two full windows, four coins, 120/120 book slots, all four settlements, and zero HTTP 429s.

```text
--mode rest --coins BTC,ETH,SOL,XRP --pre 120 --depth 20 --settlement-timeout 300
```

Coins, pre, depth, and the settlement timeout are the defaults in `/etc/prediction-research/h1.env`. `PR_REPO` can point at another checkout if you ever need a pure `9298767` tree. On that tree the wrapper subclasses `Kalshi` itself. On this checkout `Kalshi.get` already takes a shared slot (`uses_shared_budget`), so the wrapper does not space the same request twice.

Three additions on top of the recorder:

1. One budget for every Kalshi call on the host: at least 0.15s between request starts (about 6.6 req/s). A 429 sets a cooldown of 2s, doubling up to 30s. State file: `/var/lib/prediction-research/run/kalshi-rate.json`.
2. In the last 120 seconds of each UTC quarter-hour, and for 20 seconds after the boundary, only H1 may take a slot. That is the book-poll window. Four coins need about four requests in each of those seconds.
3. About 8 seconds after each close, an `index_series` record from `GET /live_data/events/{event}` (the official 1-second index series).

Coinbase and Kraken are not in the Kalshi budget. They are about 90% of the ~650 MB/day the workbench measured. Rotation gzips a finished UTC day and leaves today uncompressed because the process is still appending. `python -m recorder.quality` reads `.jsonl.gz`.

```bash
sudo journalctl -u pr-h1-recorder -n 50 --no-pager
tail -f /var/lib/prediction-research/data/logs/h1.log
cat /var/lib/prediction-research/data/h1/status.json
cd /opt/prediction-research
sudo -u pr .venv/bin/python -m recorder.quality /var/lib/prediction-research/data/h1
```

A suspended VM freezes the process. On wake the recorder rechecks the wall clock and does not burst to catch up.

### H13 collector

`collectors/h13.py` follows the H13 draft pre-registration (section 4). The draft is not on main. `p` is not computed here: the Tier 1 / Tier 2 models are specified to live in `scanner/` and are not in this checkout. The collector stores raw top of book for every in-scope market every 15 seconds (`GET /events?series_ticker=...&status=open&with_nested_markets=true`) and full books on a rotation of at most four markets per poll, so `C * VWAP_ask >= $50` can be computed offline. `qualified` is left null.

Windows end at each market's `close_time`. KXTSAW opens Friday 09:00 New York of that market week (stand-in for Thursday's TSA count posting; the rulebook says by 9am ET, and one week of tsa.gov snapshots only bounds it to Friday 06:15–20:15 ET) and closes Sunday 11:59 PM ET. KXTSAD opens 05:00 New York on the close's New York date. KXHIGHNY and KXRAIN open at 10:00 local standard time on the climate day (fixed EST/CST/MST/PST, not daylight time). KXYTVIEWSW opens on the Monday after a proxy for publication of the week's first daily view (Tuesday 00:00 New York, then the next Monday) because there is no YouTube feed in this process.

F5 is successes over scheduled polls, per series, per ISO week in UTC. Dropping the H1 window (last 120s of each quarter-hour plus 20s) would cap that share at 84.4%, under the 95% bar, so those slots are still polled. Only the full-book rotation pauses then. Other roles may take at most one shared-budget slot per second in that window. An API error, a crossed book, a stale quote, or a gap over 45s is logged and breaks episodes. Missed polls are not filled in. A fault is still a hole longer than 30 minutes while the series was due.

```bash
sudo systemctl status pr-h13-collector
tail -n 5 /var/lib/prediction-research/data/h13/heartbeat.jsonl
cat /var/lib/prediction-research/data/h13/alive.json
```

### Scanner watch

```bash
sudo systemctl start pr-scanner-watch.service    # 48h, every 60s, then it stops
sudo systemctl stop pr-scanner-watch.service
```

Change `SCANNER_DURATION` or `SCANNER_EVERY` in `/etc/prediction-research/scanner.env`. A full pass over every open event is much larger than 60 seconds, and the shared budget plus the H1 pause slow it further. The unit is off by default so it does not sit on the 6.6 req/s ceiling next to H13. On a 1 GB host, leave it off.

### Clock

chrony is pointed at `time.cloudflare.com`, `pool.ntp.org`, and `time.google.com`. Google smears leap seconds, so around a leap second it can disagree with the other two by more than 50 ms. chrony should follow the majority. If `check_clock.sh` fails only in that window, do not step the clock.

```bash
chronyc tracking
sudo systemctl start pr-clock-check.service
tail -n 3 /var/lib/prediction-research/data/logs/clock.jsonl
```

The timer runs this every 5 minutes. Exit status is non-zero when the absolute offset is over 50 ms, leap status is not Normal, or chrony is unreachable.

### Health and disk

`deploy/health.sh` writes `/var/lib/prediction-research/data/health/status.json`: last-write age for H1 and H13, H13 coverage percent per series for the current New York week, gaps over 30 minutes, and the last clock line. The timer runs it every 15 minutes.

About 650 MB/day uncompressed, ~90% of it the spot proxy. `pr-rotate` gzips sealed UTC days and drops local gzip files older than 14 days (`RETAIN_DAYS`). Size the disk for a backlog, not for the happy path: 14 uncompressed days is about 10 GB, so keep at least 20 GB free and prefer 40 GB. Oracle's Always Free block allowance is 200 GB and the minimum boot volume is 47 GB, which is enough if rotation is running. The backup copies the live day plus gzipped days. `rclone copy` does not delete history. After a day is gzipped, the script removes that day's uncompressed object from the remote (`BACKUP_PRUNE_RAW=1`) so the bucket does not keep both. Plan the bucket for on the order of 650 MB per day until you have measured a gzipped day, then lower it. A year of compressed JSONL is the number you should check after week one (`du -sh /var/lib/prediction-research/data`).

## Oracle Always Free

Use an Always Free-eligible Ubuntu image. Keep the shape inside the free allowance: VM.Standard.A1.Flex totaling 2 OCPU and 12 GB, or VM.Standard.E2.1.Micro (1/8 OCPU, 1 GB). Do not resize onto a paid shape. Security list and NSG: ingress TCP 22 from your IP only. No other inbound ports.

Oracle may reclaim an Always Free instance that, over 7 days, stays under 20% CPU at the 95th percentile, under 20% network, and (A1 only) under 20% memory. The published rule is on [Always Free Resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm). This host will not clear that bar. H1 is a small Python process: about four Kalshi requests a second for two minutes each quarter-hour, plus one Coinbase read and one Kraken read per coin per second. Expect well under one core and under 1 GB RSS. On a 2 OCPU / 12 GB A1 that is under all three thresholds, so reclaim is a real risk. There is no busy-loop in this bootstrap. If losing the VM is unacceptable, use the DigitalOcean droplet or a machine you control. Keep an off-host backup either way.

Expected footprint to plan capacity, not to game the reclaim rule: H1 plus H13 RSS on the order of a few hundred MB, CPU a few percent of one core outside the two-minute book window and a short spike inside it, disk as above.

## Arm64 wheels

`pip` selects the wheel for the machine. numpy, pandas, and polars publish aarch64 wheels for CPython 3.12. pyarrow and duckdb are in `requirements.txt` and are optional for the running collectors (JSONL does not need them; parquet uses polars' own writer). If a wheel is missing, bootstrap retries line by line and continues without pyarrow or duckdb. A failure of requests, numpy, pandas, or polars stops the bootstrap.

## Rollback

```bash
sudo /opt/prediction-research/deploy/uninstall.sh            # stop units, keep data and code
sudo /opt/prediction-research/deploy/uninstall.sh --purge    # also delete /opt, /var/lib, /etc, user pr
```

`--dry-run` prints the same steps. Uninstall does not remove `/swapfile`. Delete that line from `/etc/fstab` and `swapoff /swapfile` if you added swap and want it gone.

## Verify without a full VM

```bash
shellcheck deploy/*.sh recorder_h1/supervise_h1.sh
deploy/bootstrap.sh --dry-run
systemd-analyze verify deploy/systemd/pr-*.service deploy/systemd/pr-*.timer
pytest -q
```

`systemd-analyze verify` reports missing `ExecStart` paths until the tree is at `/opt/prediction-research`. With those paths in place it exits 0. A container whose pid 1 is not systemd can run the dry-run, shellcheck, and the unit tests; it cannot start the units.
