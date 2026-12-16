"""Lossless compression of finished captures; synthetic data only."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from csi_lab import presence, storage
from tools import compact_captures
from test_presence import CONTEXT, PresenceTests


class StorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-storage-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def capture(self, status="completed", age=600):
        folder = self.root / "sessions" / "rec-1" / "rx" / "seg-0001" / "capture"
        folder.mkdir(parents=True)
        (folder / "metadata.json").write_text(json.dumps({"status": status}))
        for name in storage.CAPTURE_FILES:
            (folder / name).write_bytes((name + " line\n").encode() * 500 + b"torn")
            old = time.time() - age
            import os
            os.utime(folder / name, (old, old))
        return folder

    def test_compressed_file_reads_and_hashes_like_the_original(self):
        folder = self.capture()
        before = {n: (folder / n).read_bytes() for n in storage.CAPTURE_FILES}
        saved = storage.compress_capture(folder)
        self.assertGreater(saved, 0)
        for name, data in before.items():
            self.assertFalse((folder / name).exists())
            self.assertEqual(storage.open_binary(folder / name).read(), data)
            self.assertEqual(storage.digest(folder / name), hashlib.sha256(data).hexdigest())
            self.assertEqual(oct((folder / (name + ".gz")).stat().st_mode & 0o777), "0o600")
        self.assertTrue(storage.exists(folder / "raw.log"))
        self.assertEqual(storage.compress_capture(folder), 0)  # Already done.

    def test_a_segment_that_may_still_be_written_is_left_alone(self):
        for status, age in (("running", 600), ("completed", 5)):
            folder = self.capture(status, age)
            self.assertEqual(storage.compress_capture(folder), 0)
            self.assertTrue((folder / "frames.jsonl").exists())
            self.assertFalse((folder / "frames.jsonl.gz").exists())
            for path in folder.iterdir():
                path.unlink()
            folder.rmdir()
            (self.root / "sessions" / "rec-1" / "rx" / "seg-0001").rmdir()

    def test_the_original_survives_when_verification_fails(self):
        folder = self.capture()
        with mock.patch.object(storage, "_hash", return_value="0" * 64):
            with self.assertRaises(OSError):
                storage.compress_capture(folder)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["frames.jsonl", "metadata.json", "raw.log"])

    def test_tool_compresses_a_data_directory_and_counts_failures(self):
        self.capture()
        result = compact_captures.compact(self.root)
        self.assertEqual((result["segments"], result["failed"]), (1, 0))
        self.assertEqual(compact_captures.compact(self.root)["segments"], 0)


class CompressedAnalysisTests(unittest.TestCase):
    capture = PresenceTests.capture

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-storage-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_extraction_is_identical_after_compression(self):
        folder = self.capture("one", amplitudes=[10, 12, 9])
        plain = presence.extract(folder, context_id=CONTEXT)
        self.assertGreater(storage.compress_capture(folder, now=time.time() + 600), 0)
        self.assertFalse((folder / "frames.jsonl").exists())
        packed = presence.extract(folder, context_id=CONTEXT)
        self.assertEqual(packed, plain)  # Same windows and the same capture checksum.


class PruneTests(unittest.TestCase):
    """Old nightly recordings go oldest first, only when space is short, and only the safe ones."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-prune-test-")
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.freed = 0
        self.nights = []
        for day in range(1, 11):
            self.night(f"2026-01-{day:02d}", f"rec-night-{day:02d}", datetime(2026, 1, day, 8, tzinfo=timezone.utc))
        manual = self.data / "sessions" / "rec-manual" / "rx" / "seg-0001" / "capture"
        manual.mkdir(parents=True)
        (manual / "frames.jsonl.gz").write_bytes(b"x" * 1000)

    def night(self, day, session, began):
        capture = self.data / "sessions" / session / "rx" / "seg-0001" / "capture"
        capture.mkdir(parents=True)
        (capture / "frames.jsonl.gz").write_bytes(b"x" * 1000)
        (self.data / "sessions" / session / "session.json").write_text("{}")
        (self.data / "night").mkdir(exist_ok=True)
        (self.data / "night" / f"{day}.json").write_text(json.dumps(
            {"session_id": session, "started_at": began.isoformat(), "minutes": 120}))
        (self.data / "night" / f"{day}-report.json").write_text("{}")

    def free(self, base_gb):
        def measure():
            used = sum(f.stat().st_size for f in (self.data / "sessions").rglob("*.gz"))
            return (base_gb * 1e9) + (10_000 - used) * 1e6  # each lost byte frees a megabyte
        return measure

    def sessions(self):
        return sorted(p.name for p in (self.data / "sessions").iterdir() if p.is_dir() and any(p.rglob("*.gz")))

    def test_nothing_is_deleted_while_space_is_plentiful(self):
        result = compact_captures.prune(self.data, trigger_gb=12, free=lambda: 50e9)
        self.assertEqual((result["removed"], len(self.sessions())), ([], 11))

    def test_oldest_nights_go_first_and_the_newest_are_kept(self):
        result = compact_captures.prune(self.data, trigger_gb=12, target_gb=12.0005, keep_nights=7, free=self.free(2))
        gone = [item["session"] for item in result["removed"]]
        self.assertEqual(gone[:2], ["rec-night-01", "rec-night-02"])
        self.assertNotIn("rec-night-04", gone)  # the newest seven are untouchable
        self.assertIn("rec-manual", self.sessions())
        self.assertEqual(len([s for s in self.sessions() if s.startswith("rec-night")]), 7)
        self.assertTrue((self.data / "sessions" / "rec-night-01" / "pruned.json").exists())
        self.assertTrue((self.data / "sessions" / "rec-night-01" / "session.json").exists())
        self.assertTrue((self.data / "night" / "2026-01-01-report.json").exists())

    def test_it_stops_as_soon_as_enough_space_is_free(self):
        result = compact_captures.prune(self.data, trigger_gb=12, target_gb=11.0, keep_nights=7, free=self.free(11.5))
        self.assertEqual([i["session"] for i in result["removed"]], ["rec-night-01"])
        self.assertFalse(result["short"])

    def test_a_labelled_or_exported_night_is_never_deleted(self):
        from csi_lab.labels import LabelStore
        store = LabelStore(self.data / "labels.jsonl")
        store.add("rx", "person_present", "seated", start_at="2026-01-01T09:00:00Z", end_at="2026-01-01T09:10:00Z")
        (self.data / "exports" / "exp-1").mkdir(parents=True)
        (self.data / "exports" / "exp-1" / "manifest.json").write_text(json.dumps({"session": "rec-night-02"}))
        result = compact_captures.prune(self.data, trigger_gb=1e9, target_gb=1e9, keep_nights=7, free=lambda: 0)
        self.assertEqual([i["session"] for i in result["removed"]], ["rec-night-03"])
        self.assertEqual({i["session"]: i["reason"] for i in result["protected"]},
                         {"rec-night-01": "an operator label overlaps it", "rec-night-02": "named by exports"})
        self.assertTrue(result["short"])

    def test_a_dry_run_deletes_nothing(self):
        before = self.sessions()
        result = compact_captures.prune(self.data, trigger_gb=1e9, target_gb=1e9, dry_run=True, free=lambda: 0)
        self.assertEqual((len(result["removed"]), self.sessions()), (3, before))
