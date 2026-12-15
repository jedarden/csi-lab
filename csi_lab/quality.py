"""Conservative capture diagnostics, separated by source and radio configuration."""

import json
import statistics
from collections import defaultdict
from pathlib import Path

from . import storage


GROUP_FIELDS = ("mac", "channel", "secondary_channel", "len", "sig_mode", "mcs",
                "bandwidth", "stbc", "rx_format", "rx_state")


def timing_summary(frames: list[dict]) -> dict:
    timestamps = [frame.get("device_timestamp_us") for frame in frames]
    unavailable = {"basis": "device_local_timestamp_us", "available": False,
                   "sample_rate_hz": None, "interval_mean_ms": None,
                   "interval_jitter_stddev_ms": None}
    if len(timestamps) < 2 or any(value is None for value in timestamps):
        return {**unavailable, "reason": "need_two_frames_with_device_timestamps"}
    intervals = []
    wraps = 0
    for previous, current in zip(timestamps, timestamps[1:]):
        if current < previous:
            if previous >= 0xC0000000 and current < 0x40000000:
                wraps += 1
                delta = current + 2**32 - previous
            else:
                return {**unavailable, "reason": "device_timestamp_reset_or_reordering"}
        else:
            delta = current - previous
        intervals.append(delta)
    elapsed = sum(intervals)
    if not elapsed:
        return {**unavailable, "reason": "zero_device_elapsed_time"}
    return {"basis": "device_local_timestamp_us", "available": True,
            "sample_rate_hz": len(intervals) * 1_000_000 / elapsed,
            "duration_seconds": elapsed / 1_000_000,
            "interval_mean_ms": statistics.mean(intervals) / 1000,
            "interval_jitter_stddev_ms": statistics.pstdev(intervals) / 1000,
            "interval_min_ms": min(intervals) / 1000,
            "interval_max_ms": max(intervals) / 1000,
            "timestamp_wraps": wraps, "duplicate_timestamps": intervals.count(0)}


def counter_summary(frames: list[dict]) -> dict:
    # ESP-CSI's id is commonly a receiver/log counter, not a radio sequence number.
    fields = ["seq" if "seq" in frame["source"] else "id" for frame in frames]
    base = {"radio_packet_loss_rate": None,
            "caveat": "Counter gaps are not a measured radio packet loss rate; filtering, interleaved sources, and malformed rows can also create gaps."}
    if len(frames) < 2 or len(set(fields)) != 1:
        return {**base, "available": False, "reason": "need_consistent_counter_field"}
    try:
        counters = [int(frame["source"][field]) for frame, field in zip(frames, fields)]
    except (ValueError, KeyError):
        return {**base, "available": False, "reason": "counter_missing_or_not_integer"}
    deltas = [current - previous for previous, current in zip(counters, counters[1:])]
    if any(delta < 0 for delta in deltas):
        return {**base, "available": False, "reason": "counter_reset_wrap_or_reordering"}
    missing = sum(max(delta - 1, 0) for delta in deltas)
    return {**base, "available": True, "field": fields[0],
            "missing_between_observed": missing, "duplicate_counters": deltas.count(0)}


def amplitude_summary(frames: list[dict]) -> dict:
    """Indexwise descriptive statistics only; no subcarrier frequency mapping."""
    per_index: list[list[float]] = []
    excluded = 0
    for frame in frames:
        excluded += 4 if frame["first_word_invalid"] else 0
        # Index refers to the original pair index, so invalid leading pairs never
        # shift valid subcarriers into a different statistics bucket.
        offset = 2 if frame["first_word_invalid"] else 0
        for index, value in enumerate(frame["amplitude"], start=offset):
            while len(per_index) <= index:
                per_index.append([])
            per_index[index].append(value)
    all_values = [value for values in per_index for value in values]
    return {"units": "exported_IQ_magnitude", "invalid_leading_samples_excluded": excluded,
            "count": len(all_values),
            "mean": statistics.mean(all_values) if all_values else None,
            "min": min(all_values) if all_values else None,
            "max": max(all_values) if all_values else None,
            "per_pair": [{"pair_index": index, "count": len(values),
                          "mean": statistics.mean(values) if values else None,
                          "stddev": statistics.pstdev(values) if values else None}
                         for index, values in enumerate(per_index)]}


def summarize(directory: Path) -> dict:
    with (directory / "metadata.json").open(encoding="utf-8") as source:
        metadata = json.load(source)
    groups = defaultdict(list)
    with storage.open_text(directory / "frames.jsonl") as source:
        for line in source:
            frame = json.loads(line)
            key = tuple(frame["source"].get(field) for field in GROUP_FIELDS)
            groups[key].append(frame)
    counts = metadata["counts"]
    candidates = counts.get("frame", 0) + counts.get("malformed", 0)
    return {"schema_version": 1, "session": metadata["session"],
            "node": metadata["node"], "label": metadata["label"],
            "synthetic": metadata["synthetic"], "capture_status": metadata["status"],
            "parser_counts": counts,
            "valid_candidate_fraction": counts.get("frame", 0) / candidates if candidates else None,
            "host_timestamp_note": "Host ingestion times are not used to estimate sampling rate.",
            "groups": [{"source_configuration": dict(zip(GROUP_FIELDS, key)),
                        "frames": len(frames), "timing": timing_summary(frames),
                        "record_counter": counter_summary(frames),
                        "amplitude": amplitude_summary(frames)}
                       for key, frames in groups.items()]}
