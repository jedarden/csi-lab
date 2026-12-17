#!/usr/bin/env python3
"""Unattended background recording in a quiet window, and how far that background drifts.

``start`` asks the running console to capture every board; ``report`` measures,
per board, how much the average signal pattern moves within that recording and
against earlier ones. A window the operator calls quiet is not a verified empty
room, so nothing here writes a label or claims presence or absence.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from csi_lab import presence, storage  # noqa: E402
from csi_lab.labels import iso, parse_time  # noqa: E402

DEFAULT_DATA = storage.default_data_root(Path(__file__).resolve().parents[1])


def _write(path: Path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(value, output, indent=2)


def _call(url, path, body=None, timeout=30):
    request = urllib.request.Request(url + path, method="GET" if body is None else "POST",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-CSI-Console": "1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _new_session(url, before, wait_seconds, poll_seconds=5):
    """The session a slow start-all eventually opened, or None."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            session = _call(url, "/api/state")["session_id"]
            if session and session != before:
                return session
        except (TimeoutError, urllib.error.URLError):
            pass  # The console is still busy starting boards.
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll_seconds)


def start(url: str, data: Path, minutes: float, wait_seconds: float = 300) -> dict:
    started = datetime.now(timezone.utc)
    refused = None
    before = _call(url, "/api/state", timeout=wait_seconds)["session_id"]
    try:
        _call(url, "/api/capture/start-all", {"minutes": minutes}, timeout=wait_seconds)
    except TimeoutError:  # No answer yet does not mean no recording.
        if not _new_session(url, before, wait_seconds):
            raise SystemExit("capture did not start: the console did not answer")
    except urllib.error.HTTPError as error:  # Already capturing is still a recording to analyse.
        refused = json.load(error).get("error")
        if refused != "every board is already capturing":  # An old session is not tonight's.
            raise SystemExit(f"capture did not start: {refused}")
    session = _call(url, "/api/state", timeout=wait_seconds)["session_id"]
    if not session:
        raise SystemExit(f"no recording session started: {refused}")
    record = {"session_id": session, "started_at": iso(started), "minutes": minutes, "refused": refused,
              "note": "Quiet window from the operator's routine; occupancy not verified, not a label."}
    _write(Path(data) / "night" / f"{started.astimezone():%Y-%m-%d}.json", record)
    return record


def _segments(node: Path, begin: datetime, end: datetime):
    """Yield (capture directory, first frame time, frame lines inside the window) per segment.

    A segment is analysed alone: a board that resets when a segment opens restarts its
    device clock there, and the analysis rejects any span that contains such a restart.
    """
    for capture in sorted(node.glob("seg-*/capture")):
        lines, first = [], None
        with storage.open_binary(capture / "frames.jsonl") as source:
            for line in source:
                try:
                    moment = parse_time(json.loads(line)["host_received_at"])
                except (ValueError, KeyError):
                    continue  # A line still being written is not a frame yet.
                if begin <= moment <= end:
                    first = first or moment
                    lines.append(line)
        if lines:
            yield capture, first, lines


def _difference(first, second) -> float:
    return statistics.median(abs(a - b) for a, b in zip(first, second))


def analyse_board(node: Path, begin, end, block_seconds, min_windows) -> dict:
    windows, frames = {}, 0  # source/PHY group -> block -> available windows
    with tempfile.TemporaryDirectory(prefix="csi-night-") as scratch:
        for capture, first, lines in _segments(node, begin, end):
            frames += len(lines)
            block = int((first - begin).total_seconds() // block_seconds)
            Path(scratch, "metadata.json").write_bytes((capture / "metadata.json").read_bytes())
            Path(scratch, "frames.jsonl").write_bytes(b"".join(lines))
            for group in presence.extract(Path(scratch), context_id="night")["groups"]:
                windows.setdefault(group["group_id"], {}).setdefault(block, []).extend(
                    w for w in group["windows"] if w["status"] == "available")
    result = {"frames": frames}
    if not frames:
        return {**result, "status": "no_frames"}
    windows = {g: {b: ws for b, ws in blocks.items() if len(ws) >= min_windows} for g, blocks in windows.items()}
    windows = {g: blocks for g, blocks in windows.items() if blocks}
    if not windows:
        return {**result, "status": "too_few_usable_windows"}
    group, chosen = max(windows.items(), key=lambda item: sum(map(len, item[1].values())))
    pairs = sorted(set.intersection(*(set(w["pair_indices"]) for ws in chosen.values() for w in ws)))
    if not pairs:
        return {**result, "status": "no_common_pairs"}

    def profile(group_windows):
        vectors = [presence._vectors(w, pairs)[0] for w in group_windows]
        return [statistics.median(v[i] for v in vectors) for i in range(len(pairs))]

    profiles = [profile(chosen[index]) for index in sorted(chosen)]
    whole = profile([w for index in sorted(chosen) for w in chosen[index]])
    return {**result, "status": "ok", "group_id": group, "pairs": pairs, "profile": whole,
            "blocks": len(profiles),
            "within_max": max(_difference(p, whole) for p in profiles),
            "largest_step": max((_difference(a, b) for a, b in zip(profiles, profiles[1:])), default=0.0)}


def report(data: Path, block_seconds=600.0, min_windows=30) -> dict:
    nights = Path(data) / "night"
    records = sorted(p for p in nights.glob("*.json") if not p.name.endswith("-report.json"))
    if not records:
        raise SystemExit("no recorded night to report on")
    record = json.loads(records[-1].read_text(encoding="utf-8"))
    begin = parse_time(record["started_at"])
    end = begin + timedelta(minutes=record["minutes"])
    session = Path(data) / "sessions" / record["session_id"]
    boards = {p.name: analyse_board(p, begin, end, block_seconds, min_windows)
              for p in sorted(session.iterdir()) if p.is_dir()}
    earlier = sorted(p for p in nights.glob("*-report.json") if p.name < f"{records[-1].stem}-report.json")
    for name, board in boards.items():
        board["against_earlier"] = {}
        for path in earlier:
            other = json.loads(path.read_text(encoding="utf-8"))["boards"].get(name, {})
            if board["status"] == "ok" and other.get("group_id") == board["group_id"]:
                before = dict(zip(other["pairs"], other["profile"]))
                shared = [(value, before[i]) for i, value in zip(board["pairs"], board["profile"]) if i in before]
                if shared:
                    board["against_earlier"][path.name[:-len("-report.json")]] = _difference(*zip(*shared))
    value = {"session_id": record["session_id"], "started_at": record["started_at"],
             "block_seconds": block_seconds, "boards": boards}
    _write(nights / f"{records[-1].stem}-report.json", value)
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="capture every board through the running console")
    begin.add_argument("--url", default="http://127.0.0.1:8790")
    begin.add_argument("--minutes", type=float, default=120)
    check = commands.add_parser("report", help="measure background drift of the latest recording")
    check.add_argument("--block-seconds", type=float, default=600)
    check.add_argument("--min-windows", type=int, default=30)
    for command in (begin, check):
        command.add_argument("--data", type=Path, default=DEFAULT_DATA)
    args = parser.parse_args(argv)
    if args.command == "start":
        print(json.dumps(start(args.url, args.data, args.minutes)))
        return 0
    value = report(args.data, args.block_seconds, args.min_windows)
    for name, board in value["boards"].items():
        if board["status"] != "ok":
            print(f"{name}: {board['status']} ({board['frames']} frames)")
            continue
        earlier = ", ".join(f"{day} {d:.3f}" for day, d in board["against_earlier"].items()) or "none yet"
        print(f"{name}: {board['frames']} frames, {board['blocks']} blocks; drift within night {board['within_max']:.3f}, "
              f"largest step {board['largest_step']:.3f}; against earlier nights: {earlier}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
