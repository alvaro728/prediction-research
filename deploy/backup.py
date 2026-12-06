"""Back up a consistent snapshot of the journal and its published archive."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
from uuid import uuid4

from deploy.health import read_only

VERSION = re.compile(r"[a-z0-9-]+")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def published_files(root, snapshot_db, verify=False):
    with read_only(snapshot_db) as db:
        if verify and db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        segments = db.execute(
            "SELECT first_id,last_id,dataset_version FROM published_segments ORDER BY first_id"
        ).fetchall()
        checkpoint = db.execute("SELECT value FROM checkpoints WHERE name='published'").fetchone()
        pending = db.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]
    if not segments or checkpoint is None:
        raise ValueError("capture has no published checkpoint")
    previous = 0
    for first, last, version in segments:
        if first != previous + 1 or last < first or not VERSION.fullmatch(version):
            raise ValueError("noncontiguous or invalid backup catalog")
        previous = last
        raw = root / "raw" / f"{first:016d}-{last:016d}.jsonl"
        dataset = root / "parquet" / version
        manifest = dataset / "manifest.json"
        info = json.loads(manifest.read_text())
        inputs = info["identity"]["inputs"]
        if len(inputs) != 1 or inputs[0]["name"] != raw.name or info["dataset_version"] != version:
            raise ValueError(f"manifest does not match segment {version}")
        files = [(raw, inputs[0])]
        for table in info["tables"].values():
            name = table["path"]
            if Path(name).name != name or not name.endswith(".parquet"):
                raise ValueError(f"invalid Parquet path in {version}")
            files.append((dataset / name, table))
        for path, spec in files:
            if not path.is_file() or path.stat().st_size != spec["bytes"]:
                raise ValueError(f"missing or truncated archive file: {path.name}")
            if verify and sha256(path) != spec["sha256"]:
                raise ValueError(f"archive checksum mismatch: {path.name}")
            yield path
        yield manifest
    if previous != checkpoint[0] or previous > pending:
        raise ValueError("published checkpoint disagrees with the journal")


def stage_capture(source, stage):
    stage.mkdir(mode=0o700)
    snapshot = stage / "capture.sqlite"
    with read_only(source / snapshot.name) as db, closing(sqlite3.connect(snapshot)) as dest:
        db.backup(dest, pages=256, sleep=0.1)
    # Archives are immutable. Hard links avoid needing an extra disk copy each night.
    for path in published_files(source, snapshot):
        target = stage / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, target)


def backup_environment():
    env = os.environ.copy()
    credentials = Path(env["CREDENTIALS_DIRECTORY"])
    env["RESTIC_PASSWORD_FILE"] = str(credentials / "restic-password")
    for variable, name in (("AWS_ACCESS_KEY_ID", "s3-key-id"), ("AWS_SECRET_ACCESS_KEY", "s3-secret-key")):
        env[variable] = (credentials / name).read_text().strip()
    return env


def backup(source, state, run=subprocess.run):
    env = backup_environment()
    if not env.get("RESTIC_REPOSITORY", "").startswith("s3:https://"):
        raise ValueError("backup requires an HTTPS S3 Restic repository")
    with tempfile.TemporaryDirectory(prefix="stage-", dir=state) as directory:
        stage = Path(directory) / "capture"
        stage_capture(source, stage)
        run(["/usr/bin/restic", "backup", "--tag", "prediction-collector", "capture"],
            cwd=directory, env=env, check=True)
    marker = state / f".last-success-{uuid4().hex}"
    marker.touch()
    marker.replace(state / "last-success")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", action="store_true", help="verify a restored capture without writing to it")
    mode.add_argument("--state", type=Path, help="private same-filesystem backup staging directory")
    args = parser.parse_args()
    try:
        if args.verify:
            count = sum(1 for _ in published_files(args.capture, args.capture / "capture.sqlite", verify=True))
            print(f"Verified SQLite integrity and {count} referenced archive files")
        else:
            backup(args.capture, args.state)
    except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.CalledProcessError) as error:
        parser.exit(1, f"backup or verification failed ({type(error).__name__})\n")


if __name__ == "__main__":
    main()
