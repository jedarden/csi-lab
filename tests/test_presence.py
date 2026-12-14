"""Original synthetic channel-feature tests, never hardware presence evidence."""

import copy
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from csi_lab.presence import extract, fit, score


ROOT = Path(__file__).resolve().parents[1]
CONTEXT = "synthetic-fixed-layout-v1"


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def capture(self, session, amplitudes=None, *, source="synthetic-source", phy="0",
                invalid=False, synthetic=True, timestamps=None, frames=None, status="completed"):
        folder = self.root / session
        folder.mkdir()
        metadata = {"session": session, "node": "synthetic-node", "synthetic": synthetic,
                    "status": status, "label": "unlabeled", "counts": {"frame": 41}}
        (folder / "metadata.json").write_text(json.dumps(metadata))
        if frames is None:
            times = timestamps if timestamps is not None else [i * 100000 for i in range(41)]
            frames = []
            for i, stamp in enumerate(times):
                amp = amplitudes[i % len(amplitudes)] if amplitudes else 10
                values = [amp, 0] * 6
                frames.append({"session": session, "node": metadata["node"], "synthetic": synthetic,
                               "csi": values, "csi_order": "imaginary,real", "first_word_invalid": invalid,
                               "device_timestamp_us": stamp,
                               "source": {"mac": source, "channel": "6", "len": str(len(values)),
                                          "sig_mode": phy, "mcs": "0", "bandwidth": "0",
                                          "first_word": str(int(invalid))},
                               # Deliberately wrong: extraction must derive from raw IQ.
                               "amplitude": [99999] * 6})
        (folder / "frames.jsonl").write_text("".join(json.dumps(row) + "\n" for row in frames))
        return folder

    def features(self, session, *args, **kwargs):
        return extract(self.capture(session, *args, **kwargs), context_id=CONTEXT)

    def declaration(self, report, **overrides):
        return {"session": report["session"], "capture_sha256": report["capture_sha256"],
                "context_id": report["context_id"], "declared_empty": True,
                "operator": "synthetic-test", "recorded_at": "synthetic-time", "note": "synthetic empty fixture",
                **overrides}

    def model(self):
        reference, calibration = self.features("reference"), self.features("calibration")
        declarations = [self.declaration(reference), self.declaration(calibration)]
        return fit(reference, calibration, declarations), reference, calibration, declarations

    def test_feature_definitions_raw_iq_and_invalid_indices(self):
        report = self.features("invalid-leading", invalid=True)
        window = report["groups"][0]["windows"][0]
        self.assertEqual(window["pair_indices"], [2, 3, 4, 5])
        self.assertEqual(report["invalid_leading_pairs_excluded"], 82)
        self.assertAlmostEqual(window["amplitude_level"], math.log1p(10))
        self.assertEqual(window["temporal_variability"], 0)
        self.assertEqual(window["person_presence"], "unknown")
        self.assertEqual(report["groups"][0]["windows"][-1]["reason"], "partial_window")

    def test_static_shift_and_temporal_candidates_are_distinct(self):
        model, *_ = self.model()
        static = score(self.features("static-change", [20]), model)["groups"][0]["windows"][0]
        self.assertEqual(static["candidates"]["level_shift"]["state"], "channel-change")
        self.assertEqual(static["candidates"]["temporal_variability"]["state"], "baseline-like")
        temporal = score(self.features("temporal-change", [8, 12]), model)["groups"][0]["windows"][0]
        self.assertEqual(temporal["candidates"]["level_shift"]["state"], "baseline-like")
        self.assertEqual(temporal["candidates"]["temporal_variability"]["state"], "channel-change")
        self.assertEqual(static["person_presence"], "unknown")
        self.assertEqual(temporal["person_presence"], "unknown")
        baseline = score(self.features("baseline"), model)
        self.assertEqual(baseline["groups"][0]["windows"][0]["state"], "baseline-like")
        self.assertEqual(baseline["person_presence"], "unknown")
        self.assertEqual(len(baseline["model_sha256"]), 64)

    def test_gain_is_a_confounder_not_person_evidence(self):
        model, *_ = self.model()
        static_gain = score(self.features("gain", [20]), model)["groups"][0]["windows"][0]
        self.assertGreater(static_gain["gain_diagnostics"]["common_mode_level_shift"], .5)
        self.assertEqual(static_gain["gain_diagnostics"]["centered_shape_change"], 0)
        temporal_gain = score(self.features("gain-varying", [8, 12]), model)["groups"][0]["windows"][0]
        self.assertGreater(temporal_gain["gain_diagnostics"]["common_mode_temporal_mad"], .1)
        self.assertEqual(temporal_gain["gain_diagnostics"]["centered_temporal_variability"], 0)
        self.assertEqual(temporal_gain["person_presence"], "unknown")

    def test_unavailable_report_without_reason_cannot_score_as_baseline(self):
        model, *_ = self.model()
        report = self.features("unavailable-report")
        report["status"] = "unavailable"
        report.pop("reason", None)
        result = score(report, model)
        self.assertEqual(result["available_fraction"], 0)
        self.assertTrue(all(window["state"] == "unavailable"
                            for group in result["groups"] for window in group["windows"]))
        self.assertEqual(result["person_presence"], "unknown")

    def test_source_phy_groups_never_blend_and_missing_group_is_unavailable(self):
        folder = self.capture("mixed")
        rows = [json.loads(line) for line in (folder / "frames.jsonl").read_text().splitlines()]
        # Same clock, independent source and PHY: three isolated groups.
        for i, row in enumerate(rows):
            if i % 3 == 1:
                row["source"]["mac"] = "other-source"
            elif i % 3 == 2:
                row["source"]["sig_mode"] = "1"
        (folder / "frames.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        report = extract(folder, context_id=CONTEXT)
        self.assertEqual(len(report["groups"]), 3)
        self.assertEqual(sum(g["frame_count"] for g in report["groups"]), 41)
        self.assertTrue(all(w["status"] == "unavailable" for g in report["groups"] for w in g["windows"]))
        model, *_ = self.model()
        result = score(self.features("wrong-source", source="other-source"), model)
        self.assertEqual(result["available_fraction"], 0)
        reasons = {w["reason"] for g in result["groups"] for w in g["windows"]}
        self.assertIn("source_phy_not_calibrated", reasons)
        self.assertIn("calibrated_source_phy_missing", reasons)
        self.assertEqual(result["group_window_denominator"], 10)

    def test_missing_stale_zero_signal_and_failed_capture_stay_unavailable(self):
        model, *_ = self.model()
        missing = score(self.features("missing", frames=[]), model)
        self.assertEqual(missing["state_counts"], {"unavailable": 1})
        self.assertEqual(missing["available_fraction"], 0)
        sparse = self.features("sparse", timestamps=[0, 100000, 200000, 300000, 400000, 500000,
                                                    600000, 700000, 2200000, 4000000])
        result = score(sparse, model)
        self.assertTrue(all(w["state"] == "unavailable" for g in result["groups"] for w in g["windows"][1:]))
        stale = self.features("gap", timestamps=[0, 10000, 20000, 30000, 40000, 50000, 60000, 70000, 4000000])
        self.assertEqual(stale["groups"][0]["windows"][0]["reason"], "stale_or_sparse_window")
        zero = self.features("zero", [0])
        self.assertEqual(zero["groups"][0]["windows"][0]["reason"], "insufficient_nonzero_pairs")
        failed = score(self.features("failed", status="failed"), model)
        self.assertEqual(failed["available_fraction"], 0)
        self.assertEqual(failed["person_presence"], "unknown")

    def test_bad_samples_missing_time_and_metadata_rejected_without_record_dump(self):
        cases = [("csi", [True, 1]), ("csi", [1, 2, 3]), ("csi", [32768, 0]),
                 ("device_timestamp_us", None), ("synthetic", False),
                 ("first_word_invalid", "1"), ("csi_order", "real,imaginary")]
        for i, (field, value) in enumerate(cases):
            with self.subTest(field=field, value=value):
                folder = self.capture(f"bad-{i}")
                rows = [json.loads(line) for line in (folder / "frames.jsonl").read_text().splitlines()]
                rows[0][field] = value
                (folder / "frames.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
                report = extract(folder, context_id=CONTEXT)
                self.assertEqual(report["rejected_frames"], 1)
                self.assertEqual(report["status"], "unavailable")
                self.assertTrue(all(w["status"] == "unavailable" for g in report["groups"] for w in g["windows"]))

    def test_timestamp_wrap_supported_reset_and_duplicate_unavailable(self):
        wrap = [((2**32 - 200000) + i * 100000) % 2**32 for i in range(41)]
        report = self.features("wrap", timestamps=wrap)
        self.assertEqual(report["device_timestamp_wraps"], 1)
        self.assertEqual(report["groups"][0]["windows"][0]["status"], "available")
        for session, times in (("reset", [100, 200, 50, 300]), ("duplicate", [100, 100, 200])):
            report = self.features(session, timestamps=times)
            self.assertEqual(report["status"], "unavailable")
            self.assertIn("device_time", report["reason"])

    def test_explicit_empty_provenance_and_independent_sessions_required(self):
        model, reference, calibration, declarations = self.model()
        self.assertEqual(model["empty_declarations"], declarations)
        self.assertIn("no 1%", model["threshold_policy"]["interpretation"])
        self.assertEqual(model["roles"]["threshold_calibration"], "calibration")
        for field, value in (("declared_empty", False), ("operator", ""),
                             ("capture_sha256", "wrong"), ("context_id", "wrong")):
            wrong = copy.deepcopy(declarations)
            wrong[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                fit(reference, calibration, wrong)
        with self.assertRaises(ValueError):
            fit(reference, calibration, [])
        with self.assertRaises(ValueError):
            fit(reference, reference, [declarations[0]])
        reused = copy.deepcopy(calibration)
        reused["capture_sha256"] = reference["capture_sha256"]
        with self.assertRaises(ValueError):
            fit(reference, reused, [declarations[0], self.declaration(reused)])

    def test_leakage_real_synthetic_and_context_mismatch_blocked(self):
        model, reference, calibration, declarations = self.model()
        before = json.dumps(model, sort_keys=True)
        for report in (reference, calibration):
            with self.assertRaises(ValueError):
                score(report, model)
        report = self.features("heldout")
        for field, value in (("synthetic", False), ("node", "other-node"), ("context_id", "other-room"),
                             ("context_id", None), ("capture_sha256", reference["capture_sha256"])):
            wrong = copy.deepcopy(report)
            wrong[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                score(wrong, model)
        wrong = copy.deepcopy(calibration)
        wrong["synthetic"] = False
        with self.assertRaises(ValueError):
            fit(reference, wrong, declarations)
        score(report, model)
        self.assertEqual(before, json.dumps(model, sort_keys=True))

    def test_insufficient_reference_windows_no_model_and_invalid_policy(self):
        _, reference, calibration, declarations = self.model()
        with self.assertRaises(ValueError):
            fit(reference, calibration, declarations, min_windows=5)
        with self.assertRaises(ValueError):
            fit(reference, calibration, declarations, threshold_floor=0)
        for policy in ({"min_frames": True}, {"window_seconds": float("nan")},
                       {"max_gap_seconds": 0}, {"min_pairs": 0}):
            with self.subTest(policy=policy), self.assertRaises(ValueError):
                extract(self.root / "reference", **policy)

    def test_artifact_dimensions_nonfinite_thresholds_and_identity_fail_closed(self):
        model, *_ = self.model()
        report = self.features("artifact-score")
        changes = [
            ("model", lambda m: m["groups"][0]["thresholds"].update(level_shift=float("nan"))),
            ("model", lambda m: m["groups"][0]["thresholds"].update(level_shift=-1)),
            ("model", lambda m: m["groups"][0]["thresholds"].update(level_shift=True)),
            ("model", lambda m: m["groups"][0].update(reference_profile=[1])),
            ("model", lambda m: m["groups"][0].update(pair_indices=[0, 0])),
            ("model", lambda m: m["groups"][0].update(group_id="fake")),
            ("model", lambda m: m["config"].update(window_seconds=float("inf"))),
            ("model", lambda m: m.update(schema_version=True)),
            ("features", lambda f: f["groups"][0]["windows"][0].update(median_log_amplitude=[1])),
            ("features", lambda f: f["groups"][0]["windows"][0].update(mad_log_amplitude=[float("inf")] * 6)),
            ("features", lambda f: f["groups"][0]["windows"][0].update(pair_indices=[True] * 6)),
            ("features", lambda f: f["groups"][0]["source_configuration"].update(mcs="changed")),
        ]
        for kind, change in changes:
            bad_model, bad_report = copy.deepcopy(model), copy.deepcopy(report)
            change(bad_model if kind == "model" else bad_report)
            with self.subTest(kind=kind, mutation=changes.index((kind, change))), self.assertRaises(ValueError):
                score(bad_report, bad_model)

    def test_occupied_label_and_upstream_malformed_calibration_policy(self):
        _, reference, calibration, declarations = self.model()
        occupied = copy.deepcopy(reference)
        occupied["capture_label"] = "walking-person"
        with self.assertRaises(ValueError):
            fit(occupied, calibration, declarations)
        dirty = copy.deepcopy(reference)
        dirty["upstream_parser_counts"] = {"frame": 41, "malformed": 2}
        with self.assertRaises(ValueError):
            fit(dirty, calibration, declarations)
        accepted = copy.deepcopy(declarations)
        accepted[0].update(accept_upstream_malformed=True, quality_note="synthetic intentional malformed boundary")
        model = fit(dirty, calibration, accepted)
        self.assertEqual(model["upstream_parser_counts"]["reference"]["malformed"], 2)
        self.assertTrue(model["empty_declarations"][0]["accept_upstream_malformed"])
        self.assertEqual(reference["capture_label"], "unlabeled")
        self.assertIsNotNone(fit(reference, calibration, declarations))

    def test_adjacent_comparison_does_not_bridge_unavailable_windows(self):
        report = self.features("adjacent", [10, 12])
        windows = report["groups"][0]["windows"]
        self.assertIsNone(windows[0]["adjacent_level_change"])
        self.assertEqual(windows[1]["adjacent_level_change"], 0)
        self.assertEqual(windows[1]["adjacent_comparison_pairs"], 6)
        gap = self.features("adjacent-gap", timestamps=[i * 100000 for i in range(10)] +
                            [i * 100000 for i in range(20, 41)])
        windows = gap["groups"][0]["windows"]
        self.assertEqual(windows[1]["status"], "unavailable")
        self.assertIsNone(windows[2]["adjacent_level_change"])

    def test_cli_malformed_nonfinite_and_nonobject_artifacts_are_sanitized(self):
        model, *_ = self.model()
        model_path = self.root / "safe-model.json"
        model_path.write_text(json.dumps(model))
        bad = self.root / "bad-features.json"
        for contents in ('[]', '{"private_marker":1e309}', '{"private_marker":NaN}', '{'):
            bad.write_text(contents)
            completed = subprocess.run([sys.executable, "-m", "csi_lab.presence", "score", "--model", str(model_path),
                                        "--features", str(bad)], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(completed.returncode, 2)
            self.assertNotIn("Traceback", completed.stderr)
            self.assertNotIn("private_marker", completed.stderr)
            self.assertEqual(completed.stdout, "")

    def test_standalone_cli_features_fit_score_and_no_overwrite(self):
        paths = {name: self.capture(name) for name in ("cli-ref", "cli-cal", "cli-score")}
        def cli(*args):
            return subprocess.run([sys.executable, "-m", "csi_lab.presence", *map(str, args)],
                                  cwd=ROOT, capture_output=True, text=True)
        reports = {}
        for name, capture in paths.items():
            output = self.root / f"{name}.json"
            result = cli("extract", capture, "--context-id", CONTEXT, "--output", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            reports[name] = json.loads(output.read_text())
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.assertEqual(cli("extract", capture, "--output", output).returncode, 2)
        declarations = self.root / "empty.json"
        declarations.write_text(json.dumps([self.declaration(reports["cli-ref"]), self.declaration(reports["cli-cal"])]))
        model = self.root / "model.json"
        result = cli("fit", "--reference", self.root / "cli-ref.json", "--threshold-calibration", self.root / "cli-cal.json",
                     "--declarations", declarations, "--model", model)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(model.stat().st_mode & 0o777, 0o600)
        result = cli("score", "--features", self.root / "cli-score.json", "--model", model)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["person_presence"], "unknown")
        self.assertEqual(cli("score", "--features", self.root / "cli-ref.json", "--model", model).returncode, 2)


if __name__ == "__main__":
    unittest.main()
