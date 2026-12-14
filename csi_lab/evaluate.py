"""Original offline label/coordinate oracle; it does not infer positions from CSI."""

import argparse
import json
import math
from pathlib import Path


CLASSES = ("empty", "person", "large_pet")
COLUMNS = (*CLASSES, "unknown")
RULES = {
    "join": "Exact (session, sample_id), one truth row per evaluation opportunity; no time matching.",
    "truth": "class empty/person/large_pet; occupied requires position_m [x,y,z]; empty has null/omitted position.",
    "predictions": "status describes position availability. located: class person/large_pet/unknown and xyz; unknown: any class, null/omitted position; stale: class unknown, null/omitted position.",
    "common": "Nonempty string session/sample_id and boolean synthetic required; all supplied rows share synthetic; xyz are finite numbers, never booleans.",
    "classification": "Missing and stale predictions count as unknown. Accuracy denominator is all truth rows; macro F1 averages the defined empty/person/large_pet F1s (null if no truth or predicted support).",
    "location": "Score every occupied truth with a located prediction, even when class is wrong/unknown. Coverage denominator is ALL occupied truth. Conditional xyz errors alone do not establish success.",
    "quantiles": "Sorted linear interpolation at index (n-1)*p; distances and axis errors in metres.",
    "false_positives": "Person/large_pet class or located position on empty truth / all empty truth opportunities; no exposure duration or tracks/hour inferred.",
}


def _position(value):
    if not isinstance(value, list) or len(value) != 3:
        return False
    try:
        return all(type(x) in (int, float) and math.isfinite(x) for x in value)
    except OverflowError:
        return False


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError("nonfinite JSON constant")


def _read(path, role):
    rows = {}
    with Path(path).open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            context = f"{role} line {number}"
            try:
                row = json.loads(line, object_pairs_hook=_object, parse_constant=_invalid_constant)
            except (ValueError, RecursionError):
                raise ValueError(f"{context}: invalid JSON object") from None
            if not isinstance(row, dict):
                raise ValueError(f"{context}: expected object")
            if any(not isinstance(row.get(k), str) or not row[k].strip()
                   for k in ("session", "sample_id")):
                raise ValueError(f"{context}: session/sample_id must be nonempty strings")
            if type(row.get("synthetic")) is not bool:
                raise ValueError(f"{context}: synthetic must be boolean")
            label, position = row.get("class"), row.get("position_m")
            if not isinstance(label, str) or label not in COLUMNS:
                raise ValueError(f"{context}: invalid class")
            if role == "truth":
                valid = label in CLASSES and ((label == "empty" and position is None)
                                             or (label != "empty" and _position(position)))
            else:
                status = row.get("status")
                valid = ((status == "located" and label != "empty" and _position(position))
                         or (status == "unknown" and position is None)
                         or (status == "stale" and label == "unknown" and position is None))
            if not valid:
                raise ValueError(f"{context}: contradictory class/status/position or invalid xyz")
            key = row["session"], row["sample_id"]
            if key in rows:
                raise ValueError(f"{context}: duplicate session/sample_id")
            rows[key] = row
    return rows


def _quantile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower = math.floor(index)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[math.ceil(index)] * weight


def _summary(truth, predictions):
    confusion = {actual: {predicted: 0 for predicted in COLUMNS} for actual in CLASSES}
    errors, axes = [], [[], [], []]
    occupied = missing = false_positives = stale = unknown = 0
    for key, actual in truth.items():
        prediction = predictions.get(key)
        label = prediction["class"] if prediction else "unknown"
        missing += prediction is None
        stale += prediction is not None and prediction["status"] == "stale"
        unknown += label == "unknown"
        confusion[actual["class"]][label] += 1
        is_occupied = actual["class"] != "empty"
        occupied += is_occupied
        if prediction and not is_occupied and (label in ("person", "large_pet") or prediction["status"] == "located"):
            false_positives += 1
        if prediction and prediction["status"] == "located":
            if not is_occupied:
                continue
            differences = [abs(float(a) - float(p))
                           for a, p in zip(actual["position_m"], prediction["position_m"])]
            distance = math.hypot(*differences)
            if not math.isfinite(distance):
                raise ValueError("coordinate differences exceed finite metric range")
            errors.append(distance)
            for values, difference in zip(axes, differences):
                values.append(difference)
    per_class = {}
    for label in CLASSES:
        tp = confusion[label][label]
        support = sum(confusion[label].values())
        predicted = sum(confusion[actual][label] for actual in CLASSES)
        denominator = support + predicted
        per_class[label] = {"truth_count": support, "predicted_count": predicted,
                            "f1_denominator": denominator,
                            "f1": 2 * tp / denominator if denominator else None}
    f1s = [value["f1"] for value in per_class.values() if value["f1"] is not None]
    empty = len(truth) - occupied
    maximum = max(errors, default=0)
    rmse = maximum * math.sqrt(sum((e / maximum)**2 for e in errors) / len(errors)) if maximum else (0.0 if errors else None)
    return {"total_truth": len(truth), "occupied_truth": occupied, "empty_truth": empty,
            "prediction_count": len(truth) - missing, "missing_predictions": missing,
            "stale_predictions": stale, "unknown_predictions_including_missing": unknown,
            "unknown_prediction_denominator": len(truth),
            "unknown_prediction_fraction": unknown / len(truth) if truth else None,
            "confusion_matrix": confusion, "classification_denominator": len(truth),
            "class_accuracy": sum(confusion[c][c] for c in CLASSES) / len(truth) if truth else None,
            "per_class": per_class, "macro_f1": sum(f1s) / len(f1s) if f1s else None,
            "macro_f1_class_count": len(f1s), "located_occupied": len(errors),
            "occupied_location_coverage_denominator": occupied,
            "occupied_location_coverage": len(errors) / occupied if occupied else None,
            "location_error_m": {"count": len(errors), "p50": _quantile(errors, .5),
                                 "p90": _quantile(errors, .9), "rmse": rmse},
            "axis_absolute_error_m": {axis: {"count": len(values), "p50": _quantile(values, .5),
                                              "p90": _quantile(values, .9)}
                                      for axis, values in zip(("x", "y", "z"), axes)},
            "false_positive_count": false_positives, "false_positive_denominator": empty,
            "false_positive_rate": false_positives / empty if empty else None}


def evaluate(truth_path: Path, predictions_path: Path) -> dict:
    """Validate two JSONL files and report all-opportunity and conditional metrics."""
    truth = _read(truth_path, "truth")
    predictions = _read(predictions_path, "predictions")
    if not truth:
        raise ValueError("truth: empty dataset")
    if predictions.keys() - truth.keys():
        raise ValueError("predictions: session/sample_id absent from truth")
    flags = {row["synthetic"] for row in (*truth.values(), *predictions.values())}
    if len(flags) != 1:
        raise ValueError("mixed synthetic flags across supplied rows")
    synthetic = flags.pop()
    return {"schema_version": 1, "synthetic": synthetic,
            "evidence_kind": "synthetic" if synthetic else "declared_hardware",
            "disclaimer": "Caller-supplied labels and coordinates only. This tool does not estimate coordinates from CSI, verify source reality, or establish held-out independence. Declared hardware is not verified hardware. No pass/fail gates are applied.",
            "rules": RULES, "overall": _summary(truth, predictions),
            "sessions": {session: _summary({k: v for k, v in truth.items() if k[0] == session},
                                           {k: v for k, v in predictions.items() if k[0] == session})
                         for session in sorted({key[0] for key in truth})}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.truth, args.predictions)
    except (OSError, UnicodeError, ValueError) as error:
        parser.exit(2, f"evaluation error: {error}\n")
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
