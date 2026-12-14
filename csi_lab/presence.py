"""Original exploratory CSI channel-change candidates, never a person detector.

Only Python's standard library is used. Fit requires two explicitly declared
empty sessions: one fixes reference profiles, the other fits empirical thresholds.
"""

import argparse
import hashlib
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from pathlib import Path


GROUP_FIELDS = (
    "mac", "channel", "secondary_channel", "len", "sig_mode", "mcs", "bandwidth",
    "stbc", "rx_format", "rx_state", "rate", "ant", "sgi", "fec_coding",
    "smoothing", "not_sounding", "aggregation", "agc_gain", "fft_gain",
)
FEATURE_VERSION = "original-log-amplitude-v1"
LIMITATION = (
    "Exploratory channel-change scores only; person_presence remains unknown. "
    "RF traffic, gain, interference, moving objects, or changed layout can cause changes. "
    "Baseline-like is not an empty-room assertion. Caller labels/context are declarations, "
    "not verified reality; synthetic data do not establish hardware performance. "
    "No body parts, size, class, position, or detection accuracy are inferred."
)


def _constant(_value):
    raise ValueError("nonfinite JSON constant")


def _finite_tree(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonfinite JSON number")
    if isinstance(value, dict):
        for item in value.values():
            _finite_tree(item)
    elif isinstance(value, list):
        for item in value:
            _finite_tree(item)
    return value


def _json(path):
    try:
        return _finite_tree(json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=_constant))
    except (RecursionError, ValueError):
        raise ValueError("invalid or nonfinite JSON artifact") from None


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _median(values):
    return statistics.median(values)


def _mad(values):
    center = _median(values)
    return _median([abs(value - center) for value in values])


def _distribution(values):
    return {"count": len(values), "median": _median(values), "mad": _mad(values),
            "min": min(values), "max": max(values)}


def _finite_number(value):
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def _frame(row, metadata):
    if not isinstance(row, dict):
        raise ValueError("not_object")
    for key in ("session", "node", "synthetic"):
        if type(row.get(key)) is not type(metadata[key]) or row.get(key) != metadata[key]:
            raise ValueError("frame_metadata_mismatch")
    values, invalid = row.get("csi"), row.get("first_word_invalid")
    if (not isinstance(values, list) or not values or len(values) % 2
            or any(type(v) is not int or not -32768 <= v <= 32767 for v in values)):
        raise ValueError("invalid_csi_samples")
    if type(invalid) is not bool or row.get("csi_order") != "imaginary,real":
        raise ValueError("invalid_sample_convention")
    source = row.get("source")
    if not isinstance(source, dict):
        raise ValueError("missing_source")
    if any(not isinstance(source.get(key), str) or not source[key]
           for key in ("mac", "channel", "len", "sig_mode", "mcs", "bandwidth")):
        raise ValueError("missing_source_or_phy")
    if any(source.get(key) is not None and not isinstance(source[key], str) for key in GROUP_FIELDS):
        raise ValueError("invalid_source_or_phy")
    try:
        if int(source["len"]) != len(values):
            raise ValueError("length_mismatch")
    except (TypeError, ValueError):
        raise ValueError("length_mismatch") from None
    flag = source.get("first_word_invalid", source.get("first_word"))
    if flag is not None and flag != str(int(invalid)):
        raise ValueError("invalid_flag_disagreement")
    stamp = row.get("device_timestamp_us")
    if type(stamp) is not int or not 0 <= stamp < 2**32:
        raise ValueError("missing_or_invalid_device_time")
    first = 2 if invalid else 0
    profile = {i: math.log1p(math.hypot(values[2 * i], values[2 * i + 1]))
               for i in range(first, len(values) // 2)}
    if not profile:
        raise ValueError("no_valid_pairs")
    key = tuple(source.get(field) for field in GROUP_FIELDS)
    return key, stamp, profile, 2 if invalid else 0


def _window(index, frames, start, end, complete, config):
    result = {"index": index, "start_s": start, "end_s": end,
              "frame_count": len(frames), "status": "unavailable", "person_presence": "unknown"}
    if not complete:
        return {**result, "reason": "partial_window"}
    if len(frames) < config["min_frames"]:
        return {**result, "reason": "insufficient_frames"}
    gaps = [frames[0][0] - start, end - frames[-1][0],
            *[b[0] - a[0] for a, b in zip(frames, frames[1:])]]
    result["max_gap_s"] = max(gaps)
    if result["max_gap_s"] > config["max_gap_seconds"]:
        return {**result, "reason": "stale_or_sparse_window"}
    pairs = sorted(set.intersection(*(set(profile) for _, profile in frames)))
    active = [i for i in pairs if any(profile[i] > 0 for _, profile in frames)]
    if len(active) < config["min_pairs"]:
        return {**result, "reason": "insufficient_nonzero_pairs"}
    # Keep zeros in active pairs: missing or invalid samples never become zeros.
    profiles = [[profile[i] for i in active] for _, profile in frames]
    centers = [_median([profile[j] for profile in profiles]) for j in range(len(active))]
    mads = [_mad([profile[j] for profile in profiles]) for j in range(len(active))]
    common = [_median(profile) for profile in profiles]
    centered = [_mad([profile[j] - level for profile, level in zip(profiles, common)])
                for j in range(len(active))]
    return {**result, "status": "available", "pair_indices": active,
            "median_log_amplitude": centers, "mad_log_amplitude": mads,
            "amplitude_level": _median(centers), "temporal_variability": _median(mads),
            "common_mode_temporal_mad": _mad(common),
            "centered_temporal_variability": _median(centered)}


def extract(capture: Path, *, window_seconds=1.0, min_frames=8,
            max_gap_seconds=0.5, min_pairs=4, context_id=None) -> dict:
    """Extract disjoint, device-time window features without inventing labels.

    Window exposure spans first-to-last observed valid frame only. Missing windows
    inside that span and the partial final window remain explicit unavailable rows.
    """
    if (not _finite_number(window_seconds) or window_seconds <= 0
            or not _finite_number(max_gap_seconds) or max_gap_seconds <= 0
            or type(min_frames) is not int or min_frames < 2
            or type(min_pairs) is not int or min_pairs < 1):
        raise ValueError("invalid feature-window policy")
    if context_id is not None and (not isinstance(context_id, str) or not context_id.strip()):
        raise ValueError("context_id must be a nonempty string")
    capture = Path(capture)
    metadata = _json(capture / "metadata.json")
    if not isinstance(metadata, dict) or type(metadata.get("synthetic")) is not bool:
        raise ValueError("metadata requires boolean synthetic")
    if any(not isinstance(metadata.get(key), str) or not metadata[key].strip()
           for key in ("session", "node", "status")):
        raise ValueError("metadata requires session/node/status strings")
    config = {"window_seconds": float(window_seconds), "min_frames": min_frames,
              "max_gap_seconds": float(max_gap_seconds), "min_pairs": min_pairs}
    groups, rejected = defaultdict(list), Counter()
    count = excluded = wraps = 0
    previous = None
    elapsed_us = 0
    timing_error = None
    with (capture / "frames.jsonl").open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            count += 1
            try:
                row = json.loads(line, parse_constant=_constant)
                key, stamp, profile, masked = _frame(row, metadata)
            except (ValueError, TypeError, RecursionError) as error:
                reason = str(error) if str(error) in {
                    "not_object", "frame_metadata_mismatch", "invalid_csi_samples",
                    "invalid_sample_convention", "missing_source", "missing_source_or_phy",
                    "invalid_source_or_phy", "length_mismatch", "invalid_flag_disagreement",
                    "missing_or_invalid_device_time", "no_valid_pairs"} else "invalid_json_record"
                rejected[reason] += 1
                continue
            if previous is not None:
                delta = stamp - previous
                if delta < 0 and previous >= 0xC0000000 and stamp < 0x40000000:
                    delta += 2**32
                    wraps += 1
                elif delta <= 0:
                    timing_error = "device_time_reset_reordering_or_duplicate"
                elapsed_us += max(0, delta)
            previous = stamp
            excluded += masked
            groups[key].append((elapsed_us / 1e6, profile))
    duration = elapsed_us / 1e6
    if (math.floor(duration / window_seconds) + 1) * max(1, len(groups)) > 200000:
        raise ValueError("feature-window policy exceeds bounded analysis limit")
    unavailable = ("capture_not_completed" if metadata["status"] != "completed" else
                   "rejected_normalized_frames" if rejected else timing_error)
    result_groups = []
    for key, frames in groups.items():
        buckets = defaultdict(list)
        for stamp, profile in frames:
            buckets[math.floor(stamp / window_seconds)].append((stamp, profile))
        windows = [_window(index, buckets[index], index * window_seconds,
                           (index + 1) * window_seconds,
                           (index + 1) * window_seconds <= duration, config)
                   for index in range(math.floor(duration / window_seconds) + 1)]
        if unavailable:
            windows = [{key: value for key, value in window.items()
                        if key in ("index", "start_s", "end_s", "frame_count", "person_presence")}
                       | {"status": "unavailable", "reason": unavailable} for window in windows]
        previous_window = None
        for window in windows:
            window["adjacent_level_change"] = None
            window["adjacent_comparison_pairs"] = 0
            if (window["status"] == "available" and previous_window is not None
                    and previous_window["status"] == "available"):
                before = dict(zip(previous_window["pair_indices"], previous_window["median_log_amplitude"]))
                after = dict(zip(window["pair_indices"], window["median_log_amplitude"]))
                common = before.keys() & after.keys()
                if len(common) >= min_pairs:
                    window["adjacent_level_change"] = _median([abs(after[i] - before[i]) for i in common])
                    window["adjacent_comparison_pairs"] = len(common)
            previous_window = window
        identity = dict(zip(GROUP_FIELDS, key))
        group_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        result_groups.append({"group_id": group_id, "source_configuration": identity,
                              "frame_count": len(frames), "windows": windows})
    return {"schema_version": 1, "feature_version": FEATURE_VERSION, "kind": "window_features",
            "session": metadata["session"], "node": metadata["node"], "context_id": context_id,
            "synthetic": metadata["synthetic"], "evidence_kind": "synthetic" if metadata["synthetic"] else "declared_hardware",
            "capture_label": metadata.get("label"), "capture_status": metadata["status"],
            "capture_sha256": _digest(capture / "frames.jsonl"),
            "metadata_sha256": _digest(capture / "metadata.json"), "config": config,
            "status": "unavailable" if unavailable or not groups else "exploratory",
            "reason": unavailable or ("no_frames" if not groups else None),
            "input_records": count, "accepted_frames": sum(len(v) for v in groups.values()),
            "rejected_frames": sum(rejected.values()), "rejection_reasons": dict(rejected),
            "upstream_parser_counts": metadata.get("counts"),
            "invalid_leading_pairs_excluded": excluded, "device_timestamp_wraps": wraps,
            "observed_span_seconds": duration, "span_basis": "first_to_last_valid_device_timestamp_only",
            "gain_warning": "Uniform receiver/transmitter gain changes can alter both candidates; gain metadata may be absent. Centered diagnostics do not identify their cause.",
            "person_presence": "unknown", "limitation": LIMITATION, "groups": result_groups}


def _policy(config):
    if (not isinstance(config, dict) or set(config) != {"window_seconds", "min_frames", "max_gap_seconds", "min_pairs"}
            or any(not _finite_number(config[k]) or config[k] <= 0 for k in ("window_seconds", "max_gap_seconds"))
            or type(config["min_frames"]) is not int or config["min_frames"] < 2
            or type(config["min_pairs"]) is not int or config["min_pairs"] < 1):
        raise ValueError("invalid extraction policy artifact")


def _hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _vector(value, count=None):
    return (isinstance(value, list) and bool(value) and (count is None or len(value) == count)
            and all(_finite_number(v) and v >= 0 for v in value))


def _group(group):
    if not isinstance(group, dict) or not isinstance(group.get("source_configuration"), dict):
        raise ValueError("invalid source/PHY group artifact")
    identity = group["source_configuration"]
    if (set(identity) != set(GROUP_FIELDS)
            or any(v is not None and not isinstance(v, str) for v in identity.values())
            or any(not identity[k] for k in ("mac", "channel", "len", "sig_mode", "mcs", "bandwidth"))
            or group.get("group_id") != hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()):
        raise ValueError("source/PHY group identity mismatch")
    try:
        length = int(identity["len"])
    except ValueError:
        raise ValueError("invalid source/PHY length") from None
    if length <= 0 or length % 2:
        raise ValueError("invalid source/PHY length")
    return length // 2


def _pairs(value, limit):
    return (isinstance(value, list) and bool(value)
            and all(type(i) is int and 0 <= i < limit for i in value)
            and value == sorted(set(value)))


def _features(report):
    if (not isinstance(report, dict) or report.get("schema_version") != 1
            or type(report.get("schema_version")) is not int
            or report.get("kind") != "window_features" or report.get("feature_version") != FEATURE_VERSION
            or type(report.get("synthetic")) is not bool
            or any(not isinstance(report.get(k), str) or not report[k].strip() for k in ("session", "node"))
            or any(not _hash(report.get(k)) for k in ("capture_sha256", "metadata_sha256"))
            or report.get("status") not in ("exploratory", "unavailable")
            or not _finite_number(report.get("observed_span_seconds")) or report["observed_span_seconds"] < 0
            or not isinstance(report.get("groups"), list)):
        raise ValueError("invalid feature report header")
    _policy(report.get("config"))
    counts = report.get("upstream_parser_counts")
    if counts is not None and (not isinstance(counts, dict) or any(type(v) is not int or v < 0 for v in counts.values())):
        raise ValueError("invalid upstream parser counts")
    seen = set()
    for group in report["groups"]:
        limit = _group(group)
        if group["group_id"] in seen or not isinstance(group.get("windows"), list):
            raise ValueError("duplicate group or invalid windows")
        seen.add(group["group_id"])
        for index, window in enumerate(group["windows"]):
            if (not isinstance(window, dict) or type(window.get("index")) is not int or window["index"] != index
                    or type(window.get("frame_count")) is not int or window["frame_count"] < 0
                    or any(not _finite_number(window.get(k)) or window[k] < 0 for k in ("start_s", "end_s"))
                    or window["end_s"] <= window["start_s"]
                    or window.get("status") not in ("available", "unavailable")):
                raise ValueError("invalid feature window")
            if window["status"] == "available":
                pairs = window.get("pair_indices")
                if (not _pairs(pairs, limit) or len(pairs) < report["config"]["min_pairs"]
                        or window["frame_count"] < report["config"]["min_frames"]
                        or any(not _vector(window.get(k), len(pairs)) for k in ("median_log_amplitude", "mad_log_amplitude"))
                        or any(not _finite_number(window.get(k)) or window[k] < 0
                               for k in ("common_mode_temporal_mad", "centered_temporal_variability"))):
                    raise ValueError("invalid feature pair dimensions or values")


def _eligible(report):
    _features(report)
    if report["status"] != "exploratory":
        raise ValueError("feature report is unavailable")


def _compatible(left, right):
    for key in ("synthetic", "node", "context_id", "config", "feature_version"):
        if left.get(key) != right.get(key):
            raise ValueError(f"incompatible calibration: {key}")
    if not isinstance(left.get("context_id"), str) or not left["context_id"].strip():
        raise ValueError("explicit context_id required for calibration and scoring")


def _declaration(report, declarations):
    matches = [d for d in declarations if isinstance(d, dict) and d.get("session") == report["session"]]
    if len(matches) != 1:
        raise ValueError("one explicit empty declaration per calibration session required")
    declaration = matches[0]
    label = report.get("capture_label")
    if label is not None and not isinstance(label, str):
        raise ValueError("invalid capture label")
    tokens = set((label or "").casefold().replace("-", "_").replace(" ", "_").split("_"))
    if tokens & {"person", "people", "occupied", "pet", "pets", "walking", "walk"}:
        raise ValueError("occupied capture label contradicts empty declaration")
    malformed = (report.get("upstream_parser_counts") or {}).get("malformed", 0)
    if malformed and (declaration.get("accept_upstream_malformed") is not True
                      or not isinstance(declaration.get("quality_note"), str) or not declaration["quality_note"].strip()):
        raise ValueError("upstream malformed rows require explicit acceptance and quality_note")
    if declaration.get("declared_empty") is not True:
        raise ValueError("calibration requires declared_empty true")
    for key in ("session", "capture_sha256", "context_id"):
        if declaration.get(key) != report.get(key):
            raise ValueError(f"empty declaration provenance mismatch: {key}")
    for key in ("operator", "recorded_at", "note"):
        if not isinstance(declaration.get(key), str) or not declaration[key].strip():
            raise ValueError(f"empty declaration requires {key}")
    return dict(declaration)


def _vectors(window, indices):
    if window.get("status") != "available":
        return None
    positions = {pair: j for j, pair in enumerate(window["pair_indices"])}
    if not set(indices).issubset(positions):
        return None
    return ([window["median_log_amplitude"][positions[i]] for i in indices],
            [window["mad_log_amplitude"][positions[i]] for i in indices])


def _scores(window, model):
    vectors = _vectors(window, model["pair_indices"])
    if vectors is None:
        return None
    profile, variability = vectors
    delta = [a - b for a, b in zip(profile, model["reference_profile"])]
    common = _median(delta)
    return {"level_shift": _median([abs(value) for value in delta]),
            "temporal_variability": _median(variability), "common_mode_level_shift": common,
            "centered_shape_change": _median([abs(value - common) for value in delta])}


def fit(reference: dict, threshold_calibration: dict, declarations: list[dict], *,
        mad_multiplier=6.0, threshold_floor=0.02, min_windows=3) -> dict:
    """Freeze reference and thresholds using distinct explicitly empty sessions.

    Threshold calibration is fitting, not held-out evaluation or an FPR guarantee.
    """
    _eligible(reference)
    _eligible(threshold_calibration)
    _compatible(reference, threshold_calibration)
    if (reference["session"] == threshold_calibration["session"]
            or reference["capture_sha256"] == threshold_calibration["capture_sha256"]):
        raise ValueError("reference and threshold calibration must be distinct sessions and captures")
    if not isinstance(declarations, list):
        raise ValueError("empty declarations must be a list")
    confirmed = [_declaration(report, declarations) for report in (reference, threshold_calibration)]
    if (not _finite_number(mad_multiplier) or mad_multiplier < 0
            or not _finite_number(threshold_floor) or threshold_floor <= 0
            or type(min_windows) is not int or min_windows < 2):
        raise ValueError("invalid empirical threshold policy")
    validation_groups = {g["group_id"]: g for g in threshold_calibration["groups"]}
    models, skipped = [], []
    for group in reference["groups"]:
        windows = [w for w in group["windows"] if w["status"] == "available"]
        validation = validation_groups.get(group["group_id"])
        if len(windows) < min_windows or validation is None:
            skipped.append({"group_id": group["group_id"], "reason": "insufficient_reference_or_no_matching_source_phy"})
            continue
        indices = sorted(set.intersection(*(set(w["pair_indices"]) for w in windows)))
        if len(indices) < reference["config"]["min_pairs"]:
            skipped.append({"group_id": group["group_id"], "reason": "insufficient_common_pairs"})
            continue
        vectors = [_vectors(window, indices)[0] for window in windows]
        model = {"group_id": group["group_id"], "source_configuration": group["source_configuration"],
                 "pair_indices": indices,
                 "reference_profile": [_median([v[j] for v in vectors]) for j in range(len(indices))],
                 "reference_window_count": len(windows)}
        scores = [score for window in validation["windows"] if (score := _scores(window, model)) is not None]
        if len(scores) < min_windows:
            skipped.append({"group_id": group["group_id"], "reason": "insufficient_threshold_calibration_windows"})
            continue
        model["threshold_calibration_window_count"] = len(scores)
        model["thresholds"] = {}
        model["calibration_scores"] = {}
        for candidate in ("level_shift", "temporal_variability"):
            values = [score[candidate] for score in scores]
            threshold = _median(values) + mad_multiplier * _mad(values) + threshold_floor
            if not math.isfinite(threshold):
                raise ValueError("empirical threshold exceeds finite range")
            model["thresholds"][candidate] = threshold
            model["calibration_scores"][candidate] = {**_distribution(values),
                "fitted_threshold_exceedances": sum(value > threshold for value in values)}
        models.append(model)
    if not models:
        raise ValueError("no source/PHY group has sufficient independent empty calibration windows")
    return {"schema_version": 1, "kind": "frozen_channel_change_reference", "feature_version": FEATURE_VERSION,
            **{key: reference[key] for key in ("node", "synthetic", "context_id", "config")},
            "calibration_sessions": [reference["session"], threshold_calibration["session"]],
            "calibration_capture_sha256": [reference["capture_sha256"], threshold_calibration["capture_sha256"]],
            "calibration_metadata_sha256": [reference["metadata_sha256"], threshold_calibration["metadata_sha256"]],
            "empty_declarations": confirmed,
            "upstream_parser_counts": {r["session"]: r.get("upstream_parser_counts") for r in (reference, threshold_calibration)},
            "roles": {"reference": reference["session"], "threshold_calibration": threshold_calibration["session"]},
            "threshold_policy": {"formula": "median + multiplier * unscaled_MAD + floor",
                                 "mad_multiplier": mad_multiplier, "threshold_floor": threshold_floor,
                                 "min_windows": min_windows,
                                 "interpretation": "Empirical engineering threshold fitted on empty calibration windows; no 1% false-positive guarantee and no held-out performance estimate."},
            "person_presence": "unknown", "limitation": LIMITATION, "groups": models,
            "skipped_groups": skipped}


def score(report: dict, model: dict) -> dict:
    """Score an untouched separate session; unavailable windows remain unavailable."""
    if (not isinstance(model, dict) or model.get("schema_version") != 1
            or type(model.get("schema_version")) is not int
            or model.get("kind") != "frozen_channel_change_reference"
            or model.get("feature_version") != FEATURE_VERSION or type(model.get("synthetic")) is not bool
            or not isinstance(model.get("groups"), list) or not model["groups"]):
        raise ValueError("unsupported frozen reference")
    _policy(model.get("config"))
    policy = model.get("threshold_policy")
    if (not isinstance(policy, dict) or not _finite_number(policy.get("mad_multiplier")) or policy["mad_multiplier"] < 0
            or not _finite_number(policy.get("threshold_floor")) or policy["threshold_floor"] <= 0
            or type(policy.get("min_windows")) is not int or policy["min_windows"] < 2):
        raise ValueError("invalid frozen threshold policy")
    for key in ("calibration_sessions", "calibration_capture_sha256"):
        values = model.get(key)
        if (not isinstance(values, list) or len(values) != 2 or values[0] == values[1]
                or any(not isinstance(v, str) or not v for v in values)
                or (key.endswith("sha256") and not all(_hash(v) for v in values))):
            raise ValueError("invalid frozen calibration provenance")
    seen = set()
    for group in model["groups"]:
        limit = _group(group)
        if (group["group_id"] in seen or not _pairs(group.get("pair_indices"), limit)
                or len(group["pair_indices"]) < model["config"]["min_pairs"]
                or not _vector(group.get("reference_profile"), len(group["pair_indices"]))
                or not isinstance(group.get("thresholds"), dict)
                or set(group["thresholds"]) != {"level_shift", "temporal_variability"}
                or any(not _finite_number(v) or v < 0 for v in group["thresholds"].values())):
            raise ValueError("invalid frozen pair dimensions or thresholds")
        seen.add(group["group_id"])
    _features(report)
    _compatible(model, report)
    if (report["session"] in model["calibration_sessions"]
            or report["capture_sha256"] in model["calibration_capture_sha256"]):
        raise ValueError("scoring session/capture overlaps calibration")
    model_groups = {g["group_id"]: g for g in model["groups"]}
    groups, totals = [], Counter()
    observed = {g["group_id"]: g for g in report["groups"]}
    # A calibrated source disappearing is an unavailable opportunity, not silence.
    for group_id, calibration in model_groups.items():
        if group_id not in observed:
            count = math.floor(report["observed_span_seconds"] / report["config"]["window_seconds"]) + 1
            width = report["config"]["window_seconds"]
            observed[group_id] = {"group_id": group_id, "windows": [
                {"index": i, "start_s": i * width, "end_s": (i + 1) * width,
                 "frame_count": 0, "status": "unavailable", "reason": "calibrated_source_phy_missing"}
                for i in range(count)]}
    for group in observed.values():
        reference = model_groups.get(group["group_id"])
        windows = []
        for window in group["windows"]:
            base = {key: window[key] for key in ("index", "start_s", "end_s", "frame_count")}
            reason = ((report.get("reason") or "feature_report_unavailable")
                      if report.get("status") != "exploratory" else
                      window.get("reason") if window["status"] != "available" else
                      "source_phy_not_calibrated" if reference is None else None)
            values = _scores(window, reference) if reason is None else None
            if values is None:
                item = {**base, "state": "unavailable", "reason": reason or "calibrated_pairs_missing"}
            else:
                candidates = {name: {"score": values[name], "threshold": threshold,
                                     "state": "channel-change" if values[name] > threshold else "baseline-like"}
                              for name, threshold in reference["thresholds"].items()}
                state = "channel-change" if any(c["state"] == "channel-change" for c in candidates.values()) else "baseline-like"
                item = {**base, "state": state, "candidates": candidates,
                        "gain_diagnostics": {**{key: values[key] for key in ("common_mode_level_shift", "centered_shape_change")},
                                             **{key: window[key] for key in ("common_mode_temporal_mad", "centered_temporal_variability")}}}
            item["person_presence"] = "unknown"
            windows.append(item)
            totals[item["state"]] += 1
        groups.append({"group_id": group["group_id"], "windows": windows})
    denominator = sum(totals.values())
    return {"schema_version": 1, "kind": "exploratory_channel_change_scores",
            "session": report["session"], "synthetic": report["synthetic"], "context_id": report["context_id"],
            "model_sha256": hashlib.sha256(json.dumps(model, sort_keys=True, allow_nan=False).encode()).hexdigest(),
            "capture_sha256": report["capture_sha256"], "calibration_sessions": model["calibration_sessions"],
            "person_presence": "unknown", "limitation": LIMITATION,
            "group_window_denominator": denominator, "state_counts": dict(totals),
            "available_fraction": (denominator - totals["unavailable"]) / denominator if denominator else None,
            "groups": groups}


def _output(value, destination=None):
    text = json.dumps(value, indent=2, allow_nan=False) + "\n"
    if destination is None:
        print(text, end="")
    else:
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    features = commands.add_parser("extract", help="unlabeled exploratory features")
    features.add_argument("capture", type=Path)
    features.add_argument("--window-seconds", type=float, default=1.0)
    features.add_argument("--min-frames", type=int, default=8)
    features.add_argument("--max-gap-seconds", type=float, default=0.5)
    features.add_argument("--min-pairs", type=int, default=4)
    features.add_argument("--context-id")
    features.add_argument("--output", type=Path)
    fitting = commands.add_parser("fit", help="freeze two explicitly empty sessions")
    fitting.add_argument("--reference", type=Path, required=True)
    fitting.add_argument("--threshold-calibration", type=Path, required=True)
    fitting.add_argument("--declarations", type=Path, required=True)
    fitting.add_argument("--mad-multiplier", type=float, default=6.0)
    fitting.add_argument("--threshold-floor", type=float, default=0.02)
    fitting.add_argument("--min-windows", type=int, default=3)
    fitting.add_argument("--model", type=Path, required=True)
    scoring = commands.add_parser("score", help="score a separate recording; presence stays unknown")
    scoring.add_argument("--features", type=Path, required=True)
    scoring.add_argument("--model", type=Path, required=True)
    scoring.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "extract":
            value = extract(args.capture, window_seconds=args.window_seconds,
                            min_frames=args.min_frames, max_gap_seconds=args.max_gap_seconds,
                            min_pairs=args.min_pairs, context_id=args.context_id)
            _output(value, args.output)
        elif args.command == "fit":
            value = fit(_json(args.reference), _json(args.threshold_calibration), _json(args.declarations),
                        mad_multiplier=args.mad_multiplier, threshold_floor=args.threshold_floor,
                        min_windows=args.min_windows)
            _output(value, args.model)
        else:
            _output(score(_json(args.features), _json(args.model)), args.output)
    except (OSError, UnicodeError):
        parser.exit(2, "presence analysis error: unable to read or exclusively create analysis files\n")
    except ValueError as error:
        parser.exit(2, f"presence analysis error: {error}\n")
    except (KeyError, TypeError, IndexError, AttributeError, RecursionError):
        parser.exit(2, "presence analysis error: invalid analysis artifact structure\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
