#!/usr/bin/env python3
"""Keep capture storage in bounds without anyone watching it.

1. Gzip finished segments in place, losslessly. A file is replaced only after its
   compressed copy decompresses to identical bytes; segments still being written
   or touched in the last two minutes are skipped.
2. When free space falls below ``--trigger-gb``, delete the oldest *nightly*
   recordings (those named in ``night/*.json``) until it reaches ``--target-gb``.
   The newest ``--keep-nights`` are always kept, as is any night an operator label
   overlaps or an export or calibration names. Manual recordings are never deleted.
   A pruned night keeps its small ``session.json``, night record and drift report,
   plus a ``pruned.json`` saying what went and why.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from csi_lab import storage  # noqa: E402
from csi_lab.labels import LabelStore, iso, parse_time  # noqa: E402

DEFAULT_DATA = storage.default_data_root(Path(__file__).resolve().parents[1])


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


def _nights(data: Path):
    """Oldest-first (record path, record) for every recorded night."""
    out = []
    for path in sorted(Path(data, "night").glob("*.json")):
        if path.name.endswith("-report.json"):
            continue
        try:
            out.append((path, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return out


def _protection(data: Path, session: str, record: dict, labels):
    """Why this night must stay, or None."""
    begin = parse_time(record["started_at"])
    end = begin + timedelta(minutes=record["minutes"] + 10)
    for label in labels:
        start = parse_time(label["start_at"]) if label.get("start_at") else None
        finish = parse_time(label["end_at"]) if label.get("end_at") else datetime.now(timezone.utc)
        if start and start <= end and finish >= begin:
            return "an operator label overlaps it"
    needle = session.encode()
    for path in [*Path(data).glob("exports/**/*.json"), *Path(data).glob("calibration*/**/*.json")]:
        try:
            if needle in path.read_bytes():
                return f"named by {path.relative_to(data).parts[0]}"
        except OSError:
            continue
    return None


def prune(data: Path, trigger_gb=12.0, target_gb=16.0, keep_nights=7, dry_run=False, free=None, now=None) -> dict:
    """Delete the oldest unprotected nightly recordings while free space is short."""
    free = free or (lambda: shutil.disk_usage(data).free)
    now = now or datetime.now(timezone.utc)
    removed, kept = [], []
    if free() >= trigger_gb * 1e9:
        return {"removed": removed, "protected": kept, "free_gb": free() / 1e9, "short": False}
    store = LabelStore(Path(data, "labels.jsonl"), read_only=True)
    with store.lock:
        labels = [dict(r) for r in store.snapshot()["labels"]]
    nights = _nights(data)
    for path, record in nights[:-keep_nights] if keep_nights else nights:
        if free() >= target_gb * 1e9:
            break
        session = record["session_id"]
        folder = Path(data, "sessions", session)
        if not folder.is_dir() or Path(folder, "pruned.json").exists():
            continue
        if now - parse_time(record["started_at"]) < timedelta(hours=24):
            continue
        reason = _protection(data, session, record, labels)
        if reason:
            kept.append({"session": session, "reason": reason})
            continue
        size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
        removed.append({"session": session, "bytes": size})
        if dry_run:
            continue
        for node in folder.iterdir():
            if node.is_dir():
                shutil.rmtree(node)
        note = {"pruned_at": iso(now), "bytes_freed": size, "night": path.stem,
                "reason": f"free space below {trigger_gb} GB; oldest unprotected night removed on the operator's standing instruction",
                "kept": [path.name, path.stem + "-report.json"]}
        descriptor = _private_file(folder / "pruned.json")
        with descriptor as out:
            json.dump(note, out, indent=2)
    return {"removed": removed, "protected": kept, "free_gb": free() / 1e9,
            "short": free() < target_gb * 1e9 and not dry_run}


def _private_file(path: Path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--dry-run", action="store_true", help="count what would be compressed or deleted")
    parser.add_argument("--no-prune", action="store_true", help="compress only")
    parser.add_argument("--trigger-gb", type=float, default=12.0, help="start deleting old nights below this free space")
    parser.add_argument("--target-gb", type=float, default=16.0, help="stop deleting at this free space")
    parser.add_argument("--keep-nights", type=int, default=7, help="newest nightly recordings never deleted")
    args = parser.parse_args(argv)
    result = compact(args.data, args.dry_run)
    verb = "to compress" if args.dry_run else "compressed"
    print(f"{result['segments']} segments {verb}, {result['skipped']} skipped, {result['failed']} failed, "
          f"{result['bytes'] / 1e9:.2f} GB {'uncompressed' if args.dry_run else 'saved'}")
    status = 1 if result["failed"] else 0
    if not args.no_prune:
        gone = prune(args.data, args.trigger_gb, args.target_gb, args.keep_nights, args.dry_run)
        for item in gone["removed"]:
            print(f"{'would delete' if args.dry_run else 'deleted'} night {item['session']} ({item['bytes'] / 1e9:.2f} GB)")
        for item in gone["protected"]:
            print(f"kept night {item['session']}: {item['reason']}")
        print(f"free space {gone['free_gb']:.1f} GB")
        if gone["short"]:
            print("WARNING: still below target with nothing else safe to delete; recording stops at the console's floor", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
