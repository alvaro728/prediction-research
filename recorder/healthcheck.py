"""Exit 0 when the recorder heartbeat is fresh. Used by Docker HEALTHCHECK."""
from __future__ import annotations

import argparse
import sys

from recorder.status import STALE_SECONDS, is_fresh


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="recorder --out directory")
    parser.add_argument("--max-age", type=float, default=STALE_SECONDS)
    args = parser.parse_args(argv)
    if is_fresh(args.directory, args.max_age):
        return 0
    print(f"stale or missing heartbeat in {args.directory}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
