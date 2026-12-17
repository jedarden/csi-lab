"""Where the console and its tools keep recordings.

Capture storage belongs on the big disk. These tests pin the resolution order:
an explicit ``CSI_LAB_DATA`` override wins, a relocated root (one that carries
its ``sessions/`` directory) is used once the operator has moved the data there,
and the repository-local location keeps working until then.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from csi_lab import storage


class DefaultDataRootTest(unittest.TestCase):
    def test_repository_fallback_until_relocated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = storage.default_data_root(Path(tmp))
            self.assertEqual(root, Path(tmp) / "data" / "console")

    def test_relocated_root_used_once_sessions_exist(self):
        with tempfile.TemporaryDirectory() as tmp, \
                tempfile.TemporaryDirectory(dir=tmp) as relocated:
            (Path(relocated) / "sessions").mkdir()
            with mock.patch.object(storage, "RELOCATED_DATA", Path(relocated)):
                root = storage.default_data_root(Path(tmp))
            self.assertEqual(root, Path(relocated))

    def test_bare_relocated_directory_does_not_flip_storage(self):
        with tempfile.TemporaryDirectory() as tmp, \
                tempfile.TemporaryDirectory(dir=tmp) as relocated:
            # A stray empty directory there is not a moved console root.
            with mock.patch.object(storage, "RELOCATED_DATA", Path(relocated)):
                root = storage.default_data_root(Path(tmp))
            self.assertEqual(root, Path(tmp) / "data" / "console")

    def test_environment_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp, \
                tempfile.TemporaryDirectory(dir=tmp) as relocated, \
                mock.patch.object(storage, "RELOCATED_DATA", Path(relocated)), \
                mock.patch.dict(os.environ, {"CSI_LAB_DATA": str(Path(tmp) / "elsewhere")}):
            (Path(relocated) / "sessions").mkdir()
            self.assertEqual(storage.default_data_root(Path(tmp)),
                             Path(tmp) / "elsewhere")

    def test_empty_override_falls_through(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"CSI_LAB_DATA": ""}):
            self.assertEqual(storage.default_data_root(Path(tmp)),
                             Path(tmp) / "data" / "console")


if __name__ == "__main__":
    unittest.main()
