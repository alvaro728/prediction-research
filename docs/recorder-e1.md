# E1 BTC REST recorder

Use Python 3.12 from the repository root. The recorder uses public Kalshi, Coinbase, and Kraken endpoints. REST mode runs without credentials. For a full 120-slot test, start more than two minutes before the next BTC 15-minute close. The command selects the next open market and waits for the recording period. Use an empty output directory for each verification run.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q

capture_dir="$(mktemp -d /tmp/kalshi-e1.XXXXXX)"
env -u KALSHI_KEY_ID -u KALSHI_PRIVATE_KEY_PATH -u KALSHI_BASE \
  python -m recorder.record_15m --mode rest --coins BTC --windows 1 \
  --pre 120 --max-runtime 1500 --settlement-timeout 300 --out "$capture_dir"

python -m recorder.quality "$capture_dir"
python -m recorder.analyze "$capture_dir"
ls -lh "$capture_dir"
```

On macOS, run the recording command under `caffeinate -is` on AC power if the machine may sleep. A suspended host misses polls. The recorder rechecks UTC after a pause and does not send a burst to catch up. A laptop under `caffeinate` still misses windows when it suspends, and a GitHub Actions cron cannot be trusted inside the two-minute window. The always-on path is [the host guide](h1-recorder-host.md): a Docker image or a systemd unit for a small VPS or a Fly.io-style machine. That guide does not create a host.

For a longer capture, omit `--windows` and `--max-runtime`. Stop with Ctrl-C or SIGTERM. The runtime limit requests a cooperative stop and in-flight HTTP requests may take a short time to finish. A bounded run that never finishes the requested book windows exits nonzero. Inspect settlement completeness independently from the process exit status. The analyzer is an existing H1 research tool and can have no eligible windows after a short capture. It also reports `no_ask_share`, the fraction of evaluated seconds with no ask on the leading side.

## Inspect the data

```bash
python - "$capture_dir" <<'PY'
import json
import sys
from collections import Counter
from pathlib import Path

records = []
for source in sorted(Path(sys.argv[1]).glob("*.rest.jsonl")):
    records.extend(json.loads(line) for line in source.open())
print(Counter(row["kind"] for row in records))
for kind in ("run_start", "market", "book", "spot", "result", "settlement_incomplete", "run_end"):
    row = next((record for record in records if record["kind"] == kind), None)
    if row:
        print(json.dumps(row, indent=2))
PY
```

- Each UTC-day JSONL file contains a run ID and subsecond receipt times. `scheduled_ts` is the intended slot. `recv_ts` and `recv_utc` describe receipt in Unix seconds and ISO UTC. Where supplied, the upstream timestamp is preserved separately. Durations use a monotonic clock. Coinbase's ticker timestamp is the reported last trade time.
- One book slot is expected each second from `close − pre` through the last second before close. A well-formed empty book is a successful observation. A failed request, skipped slot, invalid response, or a response received at or after close is a gap. The quality report separates successful, empty, and one-sided books and breaks down missing slots. The live acceptance target is **95% or more** for a healthy, fully observed window.
- Spot coverage is reported over the same book interval, separately for Coinbase, Kraken, and the combined proxy. Each request retains its own raw response or error. The combined proxy can use a single available exchange and is available only after the relevant requests finish. It approximates the settlement benchmark. The official outcome and reported `expiration_value` come from Kalshi. The deadline is measured from market close. Responses from an in-flight request that returns after the deadline are preserved and marked late.
- A malformed or truncated tail is moved byte-for-byte into `quarantine/` when the recorder resumes. Invalid HTTP payloads are preserved with a sidecar reference. The reader skips malformed input lines, and `python -m recorder.quality "$capture_dir" --quarantine "$capture_dir/quarantine/import"` saves exact copies from externally supplied files without changing the originals. Use `--run-id` if a directory has multiple runs. Legacy logs remain analyzable, with unknown coverage denominators where schedule data is absent.
- Keep raw data outside Git. REST books are sampled views. They do not provide exchange sequence continuity, order queues, or official index ticks. Sequence-safe WebSocket recording is the next collector issue.
