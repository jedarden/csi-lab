"""Export operator-labelled intervals of one recording session for later study.

Originals are only read. Each usable interval becomes a derived capture slice
(unmodified frame rows) that ``python3 -m csi_lab.presence extract`` accepts.
Slices keep the recording session ID, so neighbouring intervals from one
recording cannot masquerade as independent sessions.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid

from . import storage
from .labels import CLOCK_BASIS, LabelStore, TRANSITION_MARGIN_SECONDS, iso, parse_time


CLOCK_NOTE = (
    "Label times and frame host_received_at both come from the console host's UTC clock. "
    "Label times are when the operator's action arrived, not when the room changed; frame "
    "times are host ingestion, not RF reception, and include unmeasured USB/SSH delay. "
    "Intervals are trimmed by the declared margin at each end; the true error is unmeasured."
)


def _private(path, data: bytes):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(data)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def session_segments(session_dir: Path):
    """Yield (node, segment name, capture directory) for stored segments."""
    for capture in sorted(Path(session_dir).glob("*/seg-*/capture")):
        yield capture.parent.parent.name, capture.parent.name, capture


def _frames(path: Path):
    """Yield complete frame lines with their ingestion times."""
    with storage.open_binary(path) as source:
        for line in source:
            if not line.endswith(b"\n"):
                break  # Still being written.
            try:
                yield parse_time(json.loads(line)["host_received_at"]), line
            except (ValueError, KeyError, TypeError):
                continue


def _label_text(record):
    if record["presence"] == "person_present":
        return "person_present:" + record["posture"]
    return record["presence"]


def export_session(root: Path, session_id: str, *, margin_seconds=TRANSITION_MARGIN_SECONDS,
                   store: LabelStore | None = None) -> dict:
    root = Path(root)
    if not session_id or "/" in session_id or session_id.startswith("."):
        raise ValueError("invalid session id")
    if not 0 <= margin_seconds <= 3600:
        raise ValueError("margin must be between 0 and 3600 seconds")
    session_dir = root / "sessions" / session_id
    if not session_dir.is_dir():
        raise ValueError("no such recording session: " + session_id)
    store = store or LabelStore(root / "labels.jsonl", read_only=True)
    with store.lock:
        labels = [dict(r) for r in store.snapshot()["labels"]]
        actions = list(store.actions)

    # First pass keeps only each segment's time span, never its frames.
    segments = []
    for node, name, capture in session_segments(session_dir):
        try:
            metadata = json.loads((capture / "metadata.json").read_text(encoding="utf-8"))
            first = last = None
            for moment, _ in _frames(capture / "frames.jsonl"):
                first, last = first or moment, moment
        except (OSError, ValueError):
            continue
        segments.append({"node": node, "segment": name, "capture": capture, "metadata": metadata,
                         "first": first, "last": last})

    export_id = datetime.now(timezone.utc).strftime("exp-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
    exports = root / "exports"
    exports.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = exports / export_id
    target.mkdir(mode=0o700)
    slices, excluded, included, wanted = [], [], [], []
    nodes = {s["node"] for s in segments}

    def exclude(record, reason, **extra):
        excluded.append({"label_id": record["label_id"], "node": record["node"], "reason": reason, **extra})

    for record in labels:
        spans = [s for s in segments if s["node"] == record["node"] and s["first"]]
        start = parse_time(record["start_at"])
        end = parse_time(record["end_at"]) if record["end_at"] else None
        if not spans or start > max(s["last"] for s in spans) or (end and end < min(s["first"] for s in spans)):
            continue  # Belongs to another recording session.
        if record["status"] != "active":
            exclude(record, "voided")
            continue
        included.append(record)
        if end is None:
            exclude(record, "still_open_end_it_before_export")
            continue
        usable = (start.timestamp() + margin_seconds, end.timestamp() - margin_seconds)
        if usable[1] <= usable[0]:
            exclude(record, "shorter_than_transition_margins")
            continue
        wanted.append((record, usable))

    matched = set()
    for segment in segments:
        overlapping = [(record, usable) for record, usable in wanted
                       if record["node"] == segment["node"] and segment["first"]
                       and segment["first"].timestamp() <= usable[1]
                       and segment["last"].timestamp() >= usable[0]]
        if not overlapping:
            continue
        frames = list(_frames(segment["capture"] / "frames.jsonl"))
        original = storage.digest(segment["capture"] / "frames.jsonl")
        metadata = segment["metadata"]
        for record, (usable_start, usable_end) in overlapping:
            chosen = [line for moment, line in frames
                      if usable_start <= moment.timestamp() <= usable_end]
            if not chosen:
                continue
            matched.add(record["label_id"])
            if metadata.get("status") != "completed":
                exclude(record, "segment_not_completed", segment=segment["segment"],
                        capture_status=metadata.get("status"))
                continue
            node = segment["node"]
            directory = target / node / f"{record['label_id']}-{segment['segment']}"
            directory.mkdir(mode=0o700, parents=True)
            frames_bytes = b"".join(chosen)
            sliced = {"schema_version": 1, "session": metadata["session"], "node": metadata["node"],
                      "label": _label_text(record), "synthetic": metadata["synthetic"],
                      "status": "completed", "counts": metadata.get("counts"),
                      "counts_scope": "whole source segment, not this slice",
                      "derived_from": {"capture": str(segment["capture"].relative_to(root)),
                                       "frames_sha256": original,
                                       "label_id": record["label_id"],
                                       "label_revision": record["revision"], "export_id": export_id}}
            _private(directory / "frames.jsonl", frames_bytes)
            _private(directory / "metadata.json", (json.dumps(sliced, indent=2) + "\n").encode())
            slices.append({"path": str(directory.relative_to(target)), "node": node,
                           "session": metadata["session"], "label_id": record["label_id"],
                           "label": sliced["label"], "confirmed_empty": record["confirmed_empty"],
                           "synthetic": metadata["synthetic"], "frames": len(chosen),
                           "capture_sha256": _sha256(frames_bytes),
                           "usable_start_at": iso(datetime.fromtimestamp(usable_start, timezone.utc)),
                           "usable_end_at": iso(datetime.fromtimestamp(usable_end, timezone.utc))})
    for record, _ in wanted:
        if record["label_id"] not in matched:
            exclude(record, "no_frames_inside_trimmed_interval")

    label_ids = {r["label_id"] for r in included} | {e["label_id"] for e in excluded}
    manifest = {
        "schema_version": 1, "kind": "operator_labelled_export", "export_id": export_id,
        "recording_session": session_id, "created_at": iso(datetime.now(timezone.utc)),
        "clock": {"basis": CLOCK_BASIS, "transition_margin_s": margin_seconds, "note": CLOCK_NOTE},
        "split_rule": "Every slice of one recording session belongs to the same split.",
        "label_source": "operator_report only; no label is derived from CSI",
        "unlabeled_time": "Time outside these intervals is unlabeled, never empty.",
        "synthetic": any(s["metadata"].get("synthetic") for s in segments),
        "nodes": sorted(nodes), "labels": included, "slices": slices, "excluded": excluded,
        "audit": [a for a in actions
                  if any(c["table"] == "labels" and c["id"] in label_ids for c in a["changes"])],
    }
    _private(target / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
    return {"export_id": export_id, "path": str(target), "slices": len(slices),
            "excluded": excluded, "manifest": manifest}
