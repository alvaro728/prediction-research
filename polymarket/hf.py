"""Selective reads from the Akey, Gregoire, Harvie and Martineau Polymarket dataset on Hugging Face.

Never mirrors the dataset: day partitions are downloaded one at a time, filtered,
and deleted. Raw files live under data/polymarket/raw (git-ignored).
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import requests

REPO = "vgregoire/polymarket-users"
BASE = f"https://huggingface.co/datasets/{REPO}/resolve/main"
API = f"https://huggingface.co/api/datasets/{REPO}/tree/main"
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/polymarket/raw"


def list_files(path: str) -> list[dict]:
    r = requests.get(f"{API}/{path}", params={"recursive": "true"}, timeout=60)
    r.raise_for_status()
    return [x for x in r.json() if x["type"] == "file"]


def download(path: str, dest: Path | None = None, retries: int = 3) -> Path:
    """Download one file from the dataset repo (skips if already present)."""
    dest = dest or RAW / path
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for i in range(retries):
        try:
            with requests.get(f"{BASE}/{path}", stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            tmp.rename(dest)
            return dest
        except requests.RequestException:
            if i == retries - 1:
                raise
            time.sleep(2 * (i + 1))
    return dest


def trades_path(day: dt.date) -> str:
    return f"trades/year={day:%Y}/month={day:%m}/day={day:%d}/data.parquet"


def days(start: str, end: str):
    d, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    while d <= e:
        yield d
        d += dt.timedelta(days=1)
