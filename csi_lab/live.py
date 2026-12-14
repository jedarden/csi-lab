"""Turn a growing raw CSI log into short descriptive traces and quality counters.

Feature definitions are the ones in :mod:`csi_lab.presence`, computed over small
host-time buckets for display. They describe radio-channel change only. No
threshold, occupancy decision, class or position is produced here.
"""

from __future__ import annotations

from collections import Counter, deque
import hashlib
import itertools
import json
import math
import re
import statistics

from .parser import CSIParser
from .presence import GROUP_FIELDS, _frame, _window


BUCKET_SECONDS = 2.0
WINDOW_POLICY = {"window_seconds": BUCKET_SECONDS, "min_frames": 5,
                 "max_gap_seconds": 1.0, "min_pairs": 4}
CLOSE_DELAY_SECONDS = 0.5
STALE_SECONDS = 5.0
ADJACENT_LIMIT_SECONDS = 10.0
HISTORY_POINTS = 900  # thirty minutes of two-second buckets
PROFILE_CEILING = 6.0  # log1p(|I + jQ|) stays below this for int8-scale samples
DIAGNOSTIC = re.compile(
    r"csi_lab: candidates=(\d+) emitted=(\d+) filtered=(\d+) invalid=(\d+) "
    r"oversized=(\d+) queue_drops=(\d+) output_errors=(\d+) queued=(\d+)")
DIAGNOSTIC_FIELDS = ("candidates", "emitted", "filtered", "invalid", "oversized",
                     "queue_drops", "output_errors", "queued")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class Bucket:
    def __init__(self):
        self.frames = self.malformed = 0
        self.rssi = []
        self.groups: dict[tuple, list] = {}


class StreamAnalyzer:
    """One node's live view. ``new_segment`` resets parser state, not history."""

    def __init__(self, node, session="live", synthetic=False, sequence=None):
        self.node, self.session, self.synthetic = node, session, synthetic
        # Shared across nodes so a browser can ask for points newer than one number.
        self.sequence = sequence or itertools.count(1)
        self.points = deque(maxlen=HISTORY_POINTS)
        self.counts = Counter()
        self.errors = Counter()
        self.drop_totals = Counter()
        self.watchdog = self.reboots = 0
        self.first_time = self.last_frame_time = None
        self.current_drop_fraction = None
        self.last_group = None
        self.buckets: dict[int, Bucket] = {}
        self.new_segment()

    def new_segment(self):
        self.parser = CSIParser()
        self.pending = b""
        self.segment_lines = 0
        self.diagnostic = None
        self.previous: dict[tuple, tuple] = {}  # group -> (bucket time, window)

    def feed_bytes(self, data: bytes, now: float):
        lines = (self.pending + data).split(b"\n")
        self.pending = lines.pop()
        if len(self.pending) > 65536:  # A stream with no newlines is not CSI.
            self.pending = b""
            self.counts["malformed"] += 1
            self.errors["oversized_line"] += 1
        for line in lines:
            self.feed_line(line, now)

    def feed_line(self, line: bytes, now: float):
        self.tick(now)
        self.counts["lines"] += 1
        self.segment_lines += 1
        bucket = self.buckets.setdefault(math.floor(now / BUCKET_SECONDS), Bucket())
        try:
            text = line.decode("utf-8").rstrip("\r")
        except UnicodeDecodeError:
            # The first line after opening a port is routinely partial or noisy.
            self.counts["malformed"] += 1
            self.errors["invalid_utf8"] += 1
            bucket.malformed += 1
            return
        result = self.parser.parse(text)
        self.counts[result.kind] += 1
        if result.kind == "malformed":
            self.errors[result.error or "unspecified"] += 1
            bucket.malformed += 1
        elif result.kind == "noise":
            self._noise(ANSI.sub("", text))
        elif result.kind == "frame":
            self._add_frame(result.frame, bucket, now)

    def _noise(self, text):
        match = DIAGNOSTIC.search(text)
        if match:
            current = dict(zip(DIAGNOSTIC_FIELDS, map(int, match.groups())))
            previous, self.diagnostic = self.diagnostic, current
            if previous is None:
                return
            delta = {key: current[key] - previous[key] for key in DIAGNOSTIC_FIELDS if key != "queued"}
            if any(value < 0 for value in delta.values()):
                return  # Counter reset (reboot): no rate can be computed across it.
            selected = delta["candidates"] - delta["filtered"]
            self.drop_totals.update(selected=selected, queue_drops=delta["queue_drops"],
                                    output_errors=delta["output_errors"])
            self.current_drop_fraction = delta["queue_drops"] / selected if selected > 0 else None
        elif "task_wdt" in text or "Task watchdog" in text:
            self.watchdog += 1
        elif text.startswith("rst:") or "original acquisition v" in text:
            self.reboots += 1

    def _add_frame(self, frame, bucket, now):
        row = {**frame, "session": self.session, "node": self.node, "synthetic": self.synthetic}
        try:
            key, stamp, profile, _ = _frame(row, {"session": self.session, "node": self.node,
                                                  "synthetic": self.synthetic})
        except ValueError as error:
            self.counts["rejected_frame"] += 1
            self.errors[str(error)] += 1
            return
        bucket.frames += 1
        self.first_time = self.first_time or now
        self.last_frame_time = now
        try:
            bucket.rssi.append(int(frame["source"]["rssi"]))
        except (KeyError, ValueError):
            pass
        bucket.groups.setdefault(key, []).append((stamp, profile))

    def tick(self, now: float):
        """Close every bucket whose time has passed."""
        for index in sorted(self.buckets):
            if now < (index + 1) * BUCKET_SECONDS + CLOSE_DELAY_SECONDS:
                break
            self._close(index, self.buckets.pop(index))

    def _close(self, index, bucket):
        start = index * BUCKET_SECONDS
        point = {"seq": next(self.sequence), "t": start, "frames": bucket.frames, "fps": bucket.frames / BUCKET_SECONDS,
                 "malformed": bucket.malformed, "rssi": statistics.median(bucket.rssi) if bucket.rssi else None,
                 "groups": len(bucket.groups), "group": None, "group_share": None, "level": None,
                 "variability": None, "shift": None, "profile": None, "reason": "no_frames",
                 "drop_fraction": self.current_drop_fraction}
        if bucket.groups:
            key, frames = max(bucket.groups.items(), key=lambda item: len(item[1]))
            identity = dict(zip(GROUP_FIELDS, key))
            point["group"] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:8]
            point["group_share"] = len(frames) / bucket.frames
            window = self._features(index, frames)
            point["reason"] = window.get("reason")
            if window["status"] == "available":
                point["level"] = window["amplitude_level"]
                point["variability"] = window["temporal_variability"]
                point["shift"] = self._shift(key, start, window)
                profile = [None] * (window["pair_indices"][-1] + 1)
                for pair, value in zip(window["pair_indices"], window["median_log_amplitude"]):
                    profile[pair] = min(255, max(0, round(value / PROFILE_CEILING * 255)))
                point["profile"] = profile
                self.previous[key] = (start, window)
        self.points.append(point)

    @staticmethod
    def _features(index, frames):
        """Window features on the device clock, unwrapping the 32-bit counter."""
        times, elapsed, previous = [], 0, None
        for stamp, _ in frames:
            if previous is not None:
                delta = stamp - previous
                if delta < 0 and previous >= 0xC0000000 and stamp < 0x40000000:
                    delta += 2**32
                if delta <= 0:
                    return {"status": "unavailable", "reason": "device_time_reset_or_reordering"}
                elapsed += delta
            previous = stamp
            times.append(elapsed / 1e6)
        samples = [(time, profile) for time, (_, profile) in zip(times, frames)]
        return _window(index, samples, 0.0, times[-1], True, WINDOW_POLICY)

    def _shift(self, key, start, window):
        """Median profile change against this group's previous available window."""
        before_time, before = self.previous.get(key, (None, None))
        if before is None or start - before_time > ADJACENT_LIMIT_SECONDS:
            return None
        old = dict(zip(before["pair_indices"], before["median_log_amplitude"]))
        new = dict(zip(window["pair_indices"], window["median_log_amplitude"]))
        common = old.keys() & new.keys()
        if len(common) < WINDOW_POLICY["min_pairs"]:
            return None
        return statistics.median(abs(new[pair] - old[pair]) for pair in common)

    def quality(self, now: float) -> dict:
        self.tick(now)
        recent = [p for p in self.points if now - p["t"] <= 12]
        age = None if self.last_frame_time is None else max(0.0, now - self.last_frame_time)
        selected = self.drop_totals["selected"]
        frames = sum(p["frames"] for p in recent)
        return {"frames": self.counts["frame"], "malformed": self.counts["malformed"],
                "rejected_frames": self.counts["rejected_frame"], "lines": self.counts["lines"],
                "parse_errors": dict(self.errors),
                "fps": frames / (len(recent) * BUCKET_SECONDS) if recent else None,
                "last_frame_age_s": None if age is None else round(age, 1),
                "stale": age is None or age > STALE_SECONDS,
                "rssi": next((p["rssi"] for p in reversed(recent) if p["rssi"] is not None), None),
                "groups": recent[-1]["groups"] if recent else None,
                "group_share": recent[-1]["group_share"] if recent else None,
                "queue_drop_fraction": self.drop_totals["queue_drops"] / selected if selected > 0 else None,
                "queue_drop_fraction_latest": self.current_drop_fraction,
                "output_errors": self.drop_totals["output_errors"],
                "watchdog_events": self.watchdog, "boot_markers": self.reboots}
