"""Synthetic oracle checks; these establish no physical sensing accuracy."""

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from csi_lab.evaluate import evaluate


ROOT = Path(__file__).resolve().parents[1]


def row(sample="1", label="person", position=(1, 2, 3), **overrides):
    value = {"session": "synthetic-session", "sample_id": sample,
             "class": label, "synthetic": True, "position_m": position}
    value.update(overrides)
    return value


def prediction(sample="1", label="person", position=(1, 2, 3), status="located", **overrides):
    return row(sample, label, position, status=status, **overrides)


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.truth = Path(self.temporary.name) / "truth.jsonl"
        self.predictions = Path(self.temporary.name) / "predictions.jsonl"

    def write(self, truth, predictions):
        for path, records in ((self.truth, truth), (self.predictions, predictions)):
            path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")

    def report(self, truth, predictions):
        self.write(truth, predictions)
        return evaluate(self.truth, self.predictions)

    def test_perfect_xyz_and_classes_with_session_partition(self):
        truth = [row(), row("2", "large_pet", (3, 4, .5)),
                 row("1", "empty", None, session="second")]
        predictions = [prediction(), prediction("2", "large_pet", (3, 4, .5)),
                       prediction("1", "empty", None, "unknown", session="second")]
        report = self.report(truth, predictions)
        overall = report["overall"]
        self.assertEqual(report["evidence_kind"], "synthetic")
        self.assertEqual(overall["class_accuracy"], 1)
        self.assertEqual(overall["macro_f1"], 1)
        self.assertEqual(overall["occupied_location_coverage"], 1)
        self.assertEqual(overall["location_error_m"], {"count": 2, "p50": 0, "p90": 0, "rmse": 0})
        self.assertEqual(report["sessions"]["second"]["total_truth"], 1)
        self.assertIsNone(report["sessions"]["second"]["occupied_location_coverage"])
        self.assertIsNone(report["sessions"]["second"]["location_error_m"]["p50"])

    def test_vertical_error_wrong_class_and_linear_quantiles(self):
        result = self.report([row(), row("2")],
                             [prediction(position=(1, 2, 5), label="large_pet"),
                              prediction("2", position=(1, 2, 7), label="unknown")])["overall"]
        self.assertEqual(result["class_accuracy"], 0)
        self.assertEqual(result["occupied_location_coverage"], 1)
        self.assertEqual(result["location_error_m"]["p50"], 3)
        self.assertAlmostEqual(result["location_error_m"]["p90"], 3.8)
        self.assertAlmostEqual(result["location_error_m"]["rmse"], math.sqrt(10))
        self.assertEqual(result["axis_absolute_error_m"]["z"]["p50"], 3)
        self.assertEqual(result["axis_absolute_error_m"]["x"]["p90"], 0)
        self.assertEqual(result["confusion_matrix"]["person"]["large_pet"], 1)
        self.assertIsNone(result["false_positive_rate"])

    def test_missing_and_stale_reduce_all_opportunity_metrics(self):
        result = self.report([row(), row("2"), row("3")],
                             [prediction(), prediction("3", "unknown", None, "stale")])["overall"]
        self.assertEqual(result["classification_denominator"], 3)
        self.assertEqual(result["class_accuracy"], 1 / 3)
        self.assertEqual(result["occupied_location_coverage"], 1 / 3)
        self.assertEqual(result["missing_predictions"], 1)
        self.assertEqual(result["stale_predictions"], 1)
        self.assertEqual(result["unknown_prediction_fraction"], 2 / 3)
        self.assertEqual(result["occupied_location_coverage_denominator"], 3)
        self.assertEqual(result["confusion_matrix"]["person"]["unknown"], 2)
        self.assertEqual(result["location_error_m"]["p90"], 0)
        self.assertEqual(result["per_class"]["person"]["f1"], .5)

    def test_all_missing_is_valid_abstention_not_zero_error(self):
        result = self.report([row()], [])["overall"]
        self.assertEqual(result["class_accuracy"], 0)
        self.assertEqual(result["occupied_location_coverage"], 0)
        self.assertEqual(result["location_error_m"]["count"], 0)
        self.assertIsNone(result["location_error_m"]["rmse"])
        self.assertIsNone(result["axis_absolute_error_m"]["z"]["p50"])

    def test_empty_false_positive_denominator_and_unknown_position(self):
        result = self.report([row("1", "empty", None), row("2", "empty", None)],
                             [prediction(), prediction("2", "unknown", None, "unknown")])["overall"]
        self.assertEqual(result["false_positive_count"], 1)
        self.assertEqual(result["false_positive_denominator"], 2)
        self.assertEqual(result["false_positive_rate"], .5)
        self.assertEqual(result["location_error_m"]["count"], 0)

    def test_declared_hardware_never_claims_verified(self):
        report = self.report([row(synthetic=False)], [prediction(synthetic=False)])
        self.assertEqual(report["evidence_kind"], "declared_hardware")
        self.assertIn("not verified hardware", report["disclaimer"])
        self.assertIn("held-out independence", report["disclaimer"])

    def test_duplicates_extras_and_empty_truth_rejected(self):
        for truth, predictions in (([row(), row()], []), ([row()], [prediction(), prediction()]),
                                   ([row()], [prediction("other")]), ([], [])):
            with self.subTest(truth_count=len(truth), prediction_count=len(predictions)):
                self.write(truth, predictions)
                with self.assertRaises(ValueError):
                    evaluate(self.truth, self.predictions)

    def test_invalid_schema_nonfinite_boolean_and_mixed_rejected(self):
        cases = [([row(position=(True, 2, 3))], []),
                 ([row(position=(float("nan"), 2, 3))], []),
                 ([row()], [prediction(position=(1, float("inf"), 3))]),
                 ([row()], [prediction(position=(1, 2, -float("inf")))]),
                 ([row(position=(10**400, 2, 3))], []),
                 ([row(label="unknown")], []), ([row(synthetic=1)], []),
                 ([row(sample="")], []), ([row(label="empty")], []),
                 ([row(position=None)], []), ([row()], [prediction(status="bogus")]),
                 ([row()], [prediction(status="stale")]),
                 ([row()], [prediction(label="empty")]),
                 ([row()], [prediction(synthetic=False)]),
                 ([row(), row("2", synthetic=False)], [])]
        for truth, predictions in cases:
            with self.subTest(truth=truth, predictions=predictions):
                self.write(truth, predictions)
                with self.assertRaises(ValueError):
                    evaluate(self.truth, self.predictions)

    def test_malformed_errors_bound_context_without_record_dump(self):
        self.predictions.write_text("")
        for text in ('{"secret":"' + 'x' * 10000, "[]\n", "\n",
                     '{"session":"one","session":"two"}\n'):
            with self.subTest(length=len(text)):
                self.truth.write_text(text)
                with self.assertRaises(ValueError) as error:
                    evaluate(self.truth, self.predictions)
                self.assertIn("truth line 1", str(error.exception))
                self.assertLess(len(str(error.exception)), 150)
                self.assertNotIn("secret", str(error.exception))

    def test_standalone_cli_json_and_nonzero_invalid(self):
        self.write([row()], [prediction()])
        args = [sys.executable, "-m", "csi_lab.evaluate", "--truth", str(self.truth),
                "--predictions", str(self.predictions)]
        completed = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["overall"]["class_accuracy"], 1)
        self.truth.write_text("malformed\n")
        completed = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, "")
        self.assertIn("truth line 1", completed.stderr)

    def test_product_cli_example_keeps_missing_pet_in_denominators(self):
        result = subprocess.run(
            [sys.executable, "-m", "csi_lab", "evaluate", "--truth",
             "examples/evaluation-truth.synthetic.jsonl", "--predictions",
             "examples/evaluation-predictions.synthetic.jsonl"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["evidence_kind"], "synthetic")
        self.assertEqual(report["overall"]["classification_denominator"], 3)
        self.assertEqual(report["overall"]["class_accuracy"], 2 / 3)
        self.assertEqual(report["overall"]["occupied_location_coverage"], .5)
        self.assertEqual(report["overall"]["missing_predictions"], 1)

    def test_classification_survives_unknown_position_without_inventing_xyz(self):
        result = self.report([row()], [prediction(position=None, status="unknown")])["overall"]
        self.assertEqual(result["class_accuracy"], 1)
        self.assertEqual(result["unknown_prediction_fraction"], 0)
        self.assertEqual(result["occupied_location_coverage"], 0)
        self.assertIsNone(result["location_error_m"]["p50"])

    def test_class_only_person_on_empty_truth_is_false_positive(self):
        result = self.report([row(label="empty", position=None)],
                             [prediction(position=None, status="unknown")])["overall"]
        self.assertEqual(result["false_positive_count"], 1)
        self.assertEqual(result["false_positive_rate"], 1)
        self.assertEqual(result["class_accuracy"], 0)


if __name__ == "__main__":
    unittest.main()
