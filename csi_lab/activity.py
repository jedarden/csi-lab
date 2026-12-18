"""How much each board's radio channel changed, against that board's own normal.

For a stored session, every receiver/transmitter link gets a robust score per
two seconds: its temporal variability minus the link's own median, in units of
its own spread. A board's score is the median over the links it hears, so one
transmitter changing by itself does not move it.

This is change at a receiver. It is not a person detector and gives no position.
"""

from __future__ import annotations

from collections import defaultdict
import json
import math
import os
from pathlib import Path
import statistics
import tempfile

from . import presence, storage
from .labels import parse_time
from .live import BUCKET_SECONDS, WINDOW_POLICY

MIN_LINK_WINDOWS = 30
SCALE_FLOOR = 0.1  # A link that barely varies must not turn rounding noise into a huge score.


def robust_scores(values):
    """Score each value against the median and spread of the whole list."""
    centre = statistics.median(values)
    spread = 1.4826 * statistics.median(abs(v - centre) for v in values)
    spread = max(spread, SCALE_FLOOR * abs(centre), 1e-6)
    return [(v - centre) / spread for v in values]


def _segment_windows(capture: Path):
    """(host time of each available window, its variability, link id) for one segment.

    Times are anchored to the last frame: a board can hand over several seconds of
    older frames when a segment opens, which would shift a first-frame anchor.
    """
    with storage.open_text(capture / "frames.jsonl") as source:
        lines = [line for line in source.read().splitlines() if line.strip()]
    for line in reversed(lines):
        try:
            last = parse_time(json.loads(line)["host_received_at"]).timestamp()
            break
        except (ValueError, KeyError):
            continue  # A torn final line.
    else:
        return
    features = presence.extract(capture, context_id="activity", **WINDOW_POLICY)
    first = last - features["observed_span_seconds"]
    for group in features["groups"]:
        for window in group["windows"]:
            if window["status"] == "available":
                yield first + window["start_s"], window["temporal_variability"], group["group_id"][:8]


def board_series(node: Path):
    """{"links": {link: windows}, "series": [[time, score, links]]} for one board."""
    links = defaultdict(list)
    for capture in sorted(node.glob("seg-*/capture")):
        try:
            for when, value, link in _segment_windows(capture):
                links[link].append((when, value))
        except FileNotFoundError:
            continue  # A segment that never produced frames.
    scored = {}
    for link, windows in links.items():
        if len(windows) >= MIN_LINK_WINDOWS:
            scores = robust_scores([v for _, v in windows])
            scored[link] = [(t, s) for (t, _), s in zip(windows, scores)]
    steps = defaultdict(list)
    for windows in scored.values():
        for when, score in windows:
            steps[math.floor(when / BUCKET_SECONDS)].append(score)
    series = [[step * BUCKET_SECONDS, round(statistics.median(values), 2), len(values)]
              for step, values in sorted(steps.items())]
    return {"links": len(scored), "series": series}


def replay(session: Path) -> dict:
    """Per-board activity for a finished session, ready for the browser."""
    details = json.loads((session / "session.json").read_text(encoding="utf-8")) if (session / "session.json").exists() else {}
    rooms = {n["id"]: n.get("room") for n in details.get("nodes", [])}
    boards = {}
    for node in sorted(p for p in session.iterdir() if p.is_dir()):
        result = board_series(node)
        if result["series"]:
            boards[node.name] = {"room": rooms.get(node.name), **result}
    times = [row[0] for b in boards.values() for row in b["series"]]
    return {"session_id": session.name, "step_seconds": BUCKET_SECONDS,
            "start": min(times, default=None), "end": max(times) + BUCKET_SECONDS if times else None,
            "boards": boards,
            "meaning": "Change at each board against its own normal. Not a person detector; no position."}


def cached(root: Path, session: str, running: bool = False) -> dict:
    """Replay for a stored session, computed once and kept in the private data directory."""
    path = Path(root) / "activity" / f"{session}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    value = replay(Path(root) / "sessions" / session)
    if not running:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".activity-")
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, separators=(",", ":"))
        os.replace(temporary, path)
    return value
