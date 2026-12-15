"""Run bounded capture segments per node and feed them to a live analyzer.

Real acquisition is always ``tools/remote_capture.py`` (ownership guard, raw
retention, terminal restoration, per-run status). This module only schedules it
and tails the raw log it writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

from . import storage
from .live import BUCKET_SECONDS, STALE_SECONDS, StreamAnalyzer


REPOSITORY = Path(__file__).resolve().parents[1]
TRANSPORTS = ("ssh", "synthetic", "replay")
POLL_SECONDS = 0.2
STOP_GRACE_SECONDS = 20.0
STARTUP_SECONDS = 15.0
MAX_FAILURES = 3


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class NodeConfig:
    id: str
    transport: str
    room: str = ""
    ssh: str | None = None
    device: str | None = None
    baud: int = 115200
    reset: str = "none"
    jump: str | None = None
    user: str | None = None
    known_hosts: str | None = None
    remote_python: str = "python3"
    path: str | None = None
    speed: float = 1.0
    rate: float = 20.0
    silence_after: float | None = None

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", self.id or ""):
            raise ValueError("node id must be letters, digits, _ or -")
        if self.transport not in TRANSPORTS:
            raise ValueError(f"node {self.id}: transport must be one of {TRANSPORTS}")
        if self.transport == "ssh" and not self.ssh:
            raise ValueError(f"node {self.id}: ssh transport needs an ssh host")
        if self.transport == "replay" and not self.path:
            raise ValueError(f"node {self.id}: replay transport needs a capture path")
        if not self.speed > 0 or not self.rate > 0:
            raise ValueError(f"node {self.id}: speed and rate must be positive")


def load_nodes(path: Path) -> list[NodeConfig]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("nodes"), list):
        raise ValueError("node configuration needs a nodes list")
    try:
        return [NodeConfig(**entry) for entry in value["nodes"]]
    except TypeError as error:
        raise ValueError(f"unsupported node setting: {error}") from None


def kill_with_children(process):
    """Last resort: the capture tool's ssh and importer lead their own groups."""
    try:
        children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
    except OSError:
        children = []
    for child in children:
        try:
            os.killpg(int(child), signal.SIGKILL)
        except (OSError, ValueError):
            pass
    process.kill()


class SSHSegment:
    def __init__(self, config, directory, session, duration):
        self.directory = directory
        self.raw = directory / "capture" / "raw.log"
        command = [sys.executable, str(REPOSITORY / "tools" / "remote_capture.py"),
                   "--ssh", config.ssh, "--output", str(directory), "--node=" + config.id,
                   "--session=" + session, "--label=unlabeled", "--duration", str(duration),
                   "--baud", str(config.baud), "--reset", config.reset,
                   "--remote-python", config.remote_python]
        for flag, value in (("--device", config.device), ("--jump", config.jump),
                            ("--user", config.user), ("--known-hosts", config.known_hosts)):
            if value:
                command += [flag, value]
        self.log = directory.parent / (directory.name + ".controller.log")
        descriptor = os.open(self.log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as log:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                            stderr=subprocess.STDOUT, start_new_session=True,
                                            cwd=REPOSITORY, umask=0o077)

    def poll(self):
        return self.process.poll()

    def stop(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)  # Handled: raw data is kept.

    def kill(self):
        if self.process.poll() is None:
            kill_with_children(self.process)

    def result(self):
        try:
            transport = json.loads((self.directory / "transport.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tail = self.log.read_text(errors="replace").strip().splitlines()[-1:]
            return False, tail[0] if tail else "no transport record was written"
        if transport.get("status") == "completed":
            return True, None
        for event in reversed(transport.get("producer_events") or []):
            if event.get("error"):
                return False, event["error"]
        detail = transport.get("error") or transport.get("status")
        try:
            lines = [line for line in (self.directory / "producer.stderr").read_text(
                errors="replace").splitlines() if line and not line.startswith("CSI_REMOTE_EVENT")]
        except OSError:
            lines = []
        return False, f"{detail}: {lines[-1]}" if lines else detail


class SyntheticSegment:
    """Generated text through the same importer a real capture uses."""

    def __init__(self, config, directory, session, duration):
        directory.mkdir(mode=0o700)
        self.directory = directory
        self.raw = directory / "capture" / "raw.log"
        generator = [sys.executable, "-m", "csi_lab.synthetic_stream", "--duration", str(duration),
                     "--rate", str(config.rate)]
        if config.silence_after is not None:
            generator += ["--silence-after", str(config.silence_after)]
        importer = [sys.executable, "-m", "csi_lab", "capture", "--input", "-", "--synthetic",
                    "--output", str(directory / "capture"), "--node=" + config.id,
                    "--session=" + session, "--label=unlabeled"]
        self.source = subprocess.Popen(generator, stdout=subprocess.PIPE, cwd=REPOSITORY,
                                       start_new_session=True)
        self.process = subprocess.Popen(importer, stdin=self.source.stdout, cwd=REPOSITORY,
                                        stdout=subprocess.DEVNULL, start_new_session=True,
                                        umask=0o077)
        self.source.stdout.close()

    def poll(self):
        return self.process.poll() if self.source.poll() is not None else None

    def stop(self):
        if self.source.poll() is None:
            self.source.terminate()  # The importer then finishes on end of input.

    def kill(self):
        for process in (self.source, self.process):
            if process.poll() is None:
                process.kill()

    def result(self):
        ok = self.process.returncode == 0
        return ok, None if ok else "synthetic importer failed"


def replay_lines(path: Path):
    """Yield (seconds from start, raw line) using recorded ingestion times."""
    path = Path(path)
    capture = path / "capture" if (path / "capture").is_dir() else path
    times = {}
    with storage.open_text(capture / "frames.jsonl") as source:
        for line in source:
            try:
                frame = json.loads(line)
                times[frame["line_number"]] = datetime.fromisoformat(
                    frame["host_received_at"]).timestamp()
            except (ValueError, KeyError, TypeError):
                continue
    if not times:
        raise ValueError("replay capture has no timed frames")
    first = offset_time = min(times.values())
    with storage.open_binary(capture / "raw.log") as source:
        for number, line in enumerate(source, 1):
            offset_time = times.get(number, offset_time)
            yield max(0.0, offset_time - first), line.rstrip(b"\n")


class Node:
    def __init__(self, config: NodeConfig, sequence):
        self.config = config
        self.sequence = sequence
        self.lock = threading.RLock()
        self.analyzer = self._analyzer("live")
        self.thread = None
        self.stopping = threading.Event()
        self.state = "idle"
        self.error = None
        self.segment = 0
        self.run_started = self.segment_started = None
        self.ends_at = None
        self.info = {}

    def _analyzer(self, session):
        analyzer = StreamAnalyzer(self.config.id, session, self.config.transport == "synthetic",
                                  self.sequence)
        if self.config.transport == "replay":
            path = Path(self.config.path)
            capture = path / "capture" if (path / "capture").is_dir() else path
            try:
                metadata = json.loads((capture / "metadata.json").read_text(encoding="utf-8"))
                analyzer.synthetic = bool(metadata["synthetic"])
                self.info = {"recorded_at": metadata.get("started_at"),
                             "recorded_node": metadata.get("node")}
            except (OSError, ValueError, KeyError):
                self.info = {}
        return analyzer

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    @property
    def synthetic(self):
        return self.analyzer.synthetic

    def status(self, now):
        if not self.running:
            return self.state
        if self.stopping.is_set():
            return "stopping"
        last = self.analyzer.last_frame_time
        if last is not None and now - last <= STALE_SECONDS and last >= self.run_started:
            return "streaming"
        if now - self.segment_started <= STARTUP_SECONDS and (last is None or last < self.run_started):
            return "starting"
        return "stale"

    def snapshot(self, now, since, before=float("inf")):
        with self.lock:
            quality = self.analyzer.quality(now)
            points = [p for p in self.analyzer.points if since < p["seq"] < before]
            return {"id": self.config.id, "room": self.config.room, "transport": self.config.transport,
                    "host": self.config.ssh, "synthetic": self.synthetic,
                    "replay": self.config.transport == "replay", "status": self.status(now),
                    "error": self.error, "segment": self.segment,
                    "ends_at": self.ends_at if self.running else None,
                    "quality": quality, "points": points, "person_presence": "unknown",
                    **self.info}


class Controller:
    """Owns the data root, the recording session and every capture thread."""

    retry_seconds = 5.0  # multiplied by the number of consecutive failures

    def __init__(self, root: Path, nodes: list[NodeConfig], *, segment_seconds=300.0,
                 max_minutes=60.0, min_free_gb=5.0):
        if len({n.id for n in nodes}) != len(nodes) or not nodes:
            raise ValueError("node ids must be unique and at least one node is required")
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.segment_seconds, self.max_minutes = segment_seconds, max_minutes
        self.min_free_gb = min_free_gb
        self.sequence = itertools.count(1)
        self.nodes = {n.id: Node(n, self.sequence) for n in nodes}
        self.lock = threading.RLock()
        self.session = None
        self.closing = False

    def node(self, identifier) -> Node:
        if identifier not in self.nodes:
            raise ValueError("unknown node")
        return self.nodes[identifier]

    def free_gb(self):
        return shutil.disk_usage(self.root).free / 1e9

    def session_id(self):
        with self.lock:
            return self.session["session_id"] if self.session else None

    def _ensure_session(self):
        if self.session and any(n.running for n in self.nodes.values()):
            return self.session
        identifier = datetime.now(timezone.utc).strftime("rec-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:4]
        directory = self.root / "sessions" / identifier
        directory.mkdir(mode=0o700, parents=True)
        self.session = {"session_id": identifier, "started_at": utc_now()}
        record = {**self.session, "nodes": [
            {"id": n.config.id, "transport": n.config.transport, "room": n.config.room}
            for n in self.nodes.values()]}
        descriptor = os.open(directory / "session.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as output:
            json.dump(record, output, indent=2)
        return self.session

    def sessions(self):
        return sorted((p.name for p in (self.root / "sessions").glob("rec-*")), reverse=True)

    def start(self, identifier, minutes=None):
        with self.lock:
            node = self.node(identifier)
            if self.closing:
                raise ValueError("the console is shutting down")
            if node.running:
                raise ValueError("capture is already running on this node")
            minutes = self.max_minutes if minutes is None else minutes
            if type(minutes) not in (int, float) or not 0 < minutes <= 720:
                raise ValueError("minutes must be between 0 and 720")
            if node.config.transport != "replay" and self.free_gb() < self.min_free_gb:
                raise ValueError("not enough free disk space to capture")
            session = self._ensure_session()["session_id"] if node.config.transport != "replay" else None
            node.stopping = threading.Event()
            node.error = None
            node.state = "starting"
            with node.lock:
                node.analyzer = node._analyzer(session or "replay")
            node.run_started = node.segment_started = time.time()
            node.ends_at = node.run_started + minutes * 60
            target = self._replay if node.config.transport == "replay" else self._capture
            node.thread = threading.Thread(target=self._guard, args=(target, node, session), daemon=True)
            node.thread.start()

    def start_all(self, minutes=None):
        """Start every board that is not already capturing, in one shared session."""
        with self.lock:
            boards = [n for n in self.nodes.values() if n.config.transport != "replay"]
            if any(n.running and n.stopping.is_set() for n in boards):
                raise ValueError("boards are still stopping; try again in a few seconds")
            idle = [n.config.id for n in boards if not n.running]
            if not idle:
                raise ValueError("every board is already capturing")
            for identifier in idle:
                self.start(identifier, minutes)

    def stop_all(self):
        with self.lock:
            running = [n for n in self.nodes.values() if n.running]
            if not running:
                raise ValueError("no capture is running")
            for node in running:
                node.stopping.set()

    def stop(self, identifier):
        node = self.node(identifier)
        if not node.running:
            raise ValueError("no capture is running on this node")
        node.stopping.set()

    def shutdown(self):
        with self.lock:
            self.closing = True
        for node in self.nodes.values():
            node.stopping.set()
        deadline = time.monotonic() + STOP_GRACE_SECONDS + 10
        for node in self.nodes.values():
            if node.thread:
                node.thread.join(max(0.0, deadline - time.monotonic()))

    @staticmethod
    def _guard(target, node, session):
        try:
            target(node, session)
        except Exception as error:  # Surface it on the card; never die silently.
            node.state, node.error = "failed", f"{type(error).__name__}: {error}"

    def _capture(self, node, session):
        directory = self.root / "sessions" / session / node.config.id
        directory.mkdir(mode=0o700, exist_ok=True)
        kind = SSHSegment if node.config.transport == "ssh" else SyntheticSegment
        failures = 0
        while not node.stopping.is_set():
            remaining = node.ends_at - time.time()
            if remaining < 1:
                break
            if self.free_gb() < self.min_free_gb:
                node.state, node.error = "failed", "stopped: free disk space is low"
                return
            node.segment = len(list(directory.glob("seg-*.controller.log"))
                               if kind is SSHSegment else list(directory.glob("seg-*"))) + 1
            node.segment_started = time.time()
            with node.lock:
                node.analyzer.new_segment()
                frames_before = node.analyzer.counts["frame"]
            segment = kind(node.config, directory / f"seg-{node.segment:04d}", session,
                           round(min(self.segment_seconds, remaining), 3))
            self._follow(node, segment)
            ok, error = segment.result()
            if node.stopping.is_set():
                break
            received = node.analyzer.counts["frame"] > frames_before
            failures = 0 if received else failures + 1
            node.error = None if ok else error
            if failures >= MAX_FAILURES:
                node.state = "failed"
                node.error = error or f"no valid CSI frames in {MAX_FAILURES} consecutive attempts"
                return
            if failures and node.stopping.wait(self.retry_seconds * failures):
                break
        node.state = "stopped" if node.stopping.is_set() else "finished"

    def _follow(self, node, segment):
        source = None
        stop_requested = None
        try:
            while True:
                exited = segment.poll() is not None
                if source is None and segment.raw.exists():
                    source = segment.raw.open("rb")
                data = source.read(1 << 20) if source else b""
                now = time.time()
                with node.lock:
                    if data:
                        node.analyzer.feed_bytes(data, now)
                    node.analyzer.tick(now)
                if node.stopping.is_set():
                    if stop_requested is None:
                        stop_requested = time.monotonic()
                        segment.stop()
                    elif time.monotonic() - stop_requested > STOP_GRACE_SECONDS:
                        segment.kill()
                if exited and not data:
                    return
                if not data:
                    time.sleep(POLL_SECONDS)
        finally:
            if source:
                source.close()
            if segment.poll() is None:  # Analysis failed; do not abandon the capture.
                self._end(segment)

    @staticmethod
    def _end(segment):
        segment.stop()
        deadline = time.monotonic() + STOP_GRACE_SECONDS
        while segment.poll() is None and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
        if segment.poll() is None:
            segment.kill()

    def _replay(self, node, _session):
        started = time.time()
        node.segment = 1
        for offset, line in replay_lines(node.config.path):
            due = started + offset / node.config.speed
            while (wait := due - time.time()) > 0:
                if node.stopping.wait(min(wait, BUCKET_SECONDS / 4)):
                    break
                with node.lock:
                    node.analyzer.tick(time.time())
            if node.stopping.is_set() or time.time() >= node.ends_at:
                break
            with node.lock:
                node.analyzer.feed_line(line, time.time())
        node.state = "stopped" if node.stopping.is_set() else "finished"
