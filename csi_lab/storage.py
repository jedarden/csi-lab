"""Capture files, plain or gzip-compressed, read the same way.

A finished segment's ``raw.log`` and ``frames.jsonl`` may be replaced by a
``.gz`` of identical bytes. Readers go through this module so a recording keeps
one meaning either way, and every digest is of the uncompressed bytes, so a
checksum recorded before compression still matches afterwards.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import os
from pathlib import Path
import time

CAPTURE_FILES = ("raw.log", "frames.jsonl")
ACTIVE_STATUSES = ("running", "starting")
MIN_AGE_SECONDS = 120
_CHUNK = 1 << 20

# Capture storage belongs on the big disk, not in the repository: nightly bursts
# write tens of gigabytes in two hours, and the repository disk is the small one.
RELOCATED_DATA = Path("/data/coding-home/csi-lab-console")


def default_data_root(repository):
    """Where the console and its tools keep recordings, oldest decision first.

    ``CSI_LAB_DATA`` overrides everything for one process. After the operator
    moves the console root to ``RELOCATED_DATA`` (a cutover done with the
    console stopped, since recording holds open files there), that root is used
    because a moved root always carries its ``sessions/`` directory; a bare or
    stray directory there does not flip storage. Until the move, and on hosts
    without that disk path, the repository-local ``data/console`` keeps working
    unchanged.
    """
    override = os.environ.get("CSI_LAB_DATA")
    if override:
        return Path(override)
    if (RELOCATED_DATA / "sessions").is_dir():
        return RELOCATED_DATA
    return Path(repository) / "data" / "console"


def open_binary(path):
    path = Path(path)
    try:
        return path.open("rb")
    except FileNotFoundError:  # Compressed between a check and this open, or earlier.
        return gzip.open(path.with_name(path.name + ".gz"), "rb")


def open_text(path, encoding="utf-8"):
    return io.TextIOWrapper(open_binary(path), encoding=encoding)


def exists(path) -> bool:
    path = Path(path)
    return path.exists() or path.with_name(path.name + ".gz").exists()


def digest(path) -> str:
    """SHA-256 of the file's uncompressed bytes."""
    return _hash(open_binary(path))


def _hash(source) -> str:
    result = hashlib.sha256()
    with source:
        while chunk := source.read(_CHUNK):
            result.update(chunk)
    return result.hexdigest()


def compress_file(path: Path) -> int:
    """Replace ``path`` with ``path.gz`` after proving the bytes decompress identically.

    Returns the bytes saved. The original is removed only once the verified
    compressed copy is durable under its final name.
    """
    path = Path(path)
    final = path.with_name(path.name + ".gz")
    temporary = path.with_name(path.name + ".gz.tmp")
    expected = hashlib.sha256()
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as target:
            with gzip.GzipFile(filename="", mode="wb", fileobj=target, compresslevel=6, mtime=0) as packed:
                with path.open("rb") as source:
                    while chunk := source.read(_CHUNK):
                        expected.update(chunk)
                        packed.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        if _hash(gzip.open(temporary, "rb")) != expected.hexdigest():
            raise OSError(f"compressed copy of {path} does not decompress to the same bytes")
        stat = path.stat()
        os.utime(temporary, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        os.replace(temporary, final)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    saved = stat.st_size - final.stat().st_size
    path.unlink()
    return saved


def compress_capture(capture, now=None) -> int:
    """Compress a finished capture directory's files; skip one that may still be written."""
    import json

    capture = Path(capture)
    try:
        status = json.loads((capture / "metadata.json").read_text(encoding="utf-8")).get("status")
    except (OSError, ValueError):
        return 0
    if not isinstance(status, str) or status in ACTIVE_STATUSES:
        return 0
    now = time.time() if now is None else now
    saved = 0
    for name in CAPTURE_FILES:
        path = capture / name
        if path.is_file() and now - path.stat().st_mtime >= MIN_AGE_SECONDS:
            saved += compress_file(path)
    return saved
