"""Synthetic overnight drift report contracts; no hardware and no sensing evidence."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from csi_lab.parser import CSIParser, LEGACY_HEADER
from csi_lab.synthetic_stream import row
from tools import night_baseline


BASE = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)


class NightReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-night-test-")
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)

    def night(self, day, session, phases):
        """Twenty frames a second; each 20 s block holds one fixed signal pattern."""
        capture = self.data / "sessions" / session / "rx" / "seg-0001" / "capture"
        capture.mkdir(parents=True)
        parser = CSIParser()
        parser.parse(",".join(LEGACY_HEADER))
        lines = []
        for index in range(len(phases) * 400):
            frame = parser.parse(row(index, 1_000_000 + index * 50_000, phases[index // 400])).frame
            lines.append(json.dumps({"schema_version": 1, "line_number": index + 2,
                                     "host_received_at": (BASE + timedelta(seconds=index / 20)).isoformat(),
                                     "node": "rx", "session": session, "label": "unlabeled",
                                     "synthetic": True, **frame}) + "\n")
        (capture / "frames.jsonl").write_text("".join(lines) + '{"torn')
        (capture / "metadata.json").write_text(json.dumps(
            {"session": session, "node": "rx", "synthetic": True, "status": "completed",
             "label": "unlabeled", "counts": {"frame": len(lines), "malformed": 0}}))
        (self.data / "night").mkdir(exist_ok=True)
        (self.data / "night" / f"{day}.json").write_text(json.dumps(
            {"session_id": session, "started_at": BASE.isoformat(), "minutes": 5}))

    def test_drift_is_measured_within_a_night_and_against_earlier_ones(self):
        self.night("2026-01-01", "rec-one", [0, 0, 0])
        first = night_baseline.report(self.data, block_seconds=20, min_windows=5)["boards"]["rx"]
        self.assertEqual((first["status"], first["blocks"], first["against_earlier"]), ("ok", 3, {}))
        self.assertLess(first["within_max"], 0.01)
        self.night("2026-01-02", "rec-two", [5, 5, 0])
        second = night_baseline.report(self.data, block_seconds=20, min_windows=5)["boards"]["rx"]
        self.assertGreater(second["largest_step"], 0.02)
        self.assertGreater(second["against_earlier"]["2026-01-01"], 0.02)
        self.assertEqual(list((self.data).glob("labels.jsonl")), [])
