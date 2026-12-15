#!/usr/bin/env python3
"""Gzip finished capture segments in place, losslessly, and report the space saved.

Each file is replaced only after its compressed copy decompresses to identical
bytes. Segments still being written, or touched in the last two minutes, are
skipped. Nothing is deleted except the uncompressed original of a verified copy.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from csi_lab import storage  # noqa: E402

DEFAULT_DATA = Path(__file__).resolve().parents[1] / "data" / "console"


def compact(data: Path, dry_run=False) -> dict:
    done = skipped = failed = saved = 0
    for capture in sorted(Path(data, "sessions").glob("*/*/seg-*/capture")):
        pending = [n for n in storage.CAPTURE_FILES if (capture / n).is_file()]
        if not pending:
            continue
        if dry_run:
            done += 1
            saved += sum((capture / n).stat().st_size for n in pending)
            continue
        try:
            gained = storage.compress_capture(capture)
        except OSError as error:
            failed += 1
            print(f"failed {capture.relative_to(data)}: {error}", file=sys.stderr)
            continue
        if gained:
            done, saved = done + 1, saved + gained
        else:
            skipped += 1
    return {"segments": done, "skipped": skipped, "failed": failed, "bytes": saved}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--dry-run", action="store_true", help="count what would be compressed (uncompressed size)")
    args = parser.parse_args(argv)
    result = compact(args.data, args.dry_run)
    verb = "to compress" if args.dry_run else "compressed"
    print(f"{result['segments']} segments {verb}, {result['skipped']} skipped, {result['failed']} failed, "
          f"{result['bytes'] / 1e9:.2f} GB {'uncompressed' if args.dry_run else 'saved'}")
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
