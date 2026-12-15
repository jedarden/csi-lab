"""Lossless compression of finished captures; synthetic data only."""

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
