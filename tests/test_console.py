"""Synthetic console, capture-supervision and HTTP contracts. No hardware is touched."""

import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest.mock import patch

import csi_lab
from csi_lab import capture_control, console
from csi_lab.capture_control import Controller, NodeConfig
from csi_lab.export import export_session
from csi_lab.labels import LabelStore
from csi_lab.live import BUCKET_SECONDS, STALE_SECONDS, StreamAnalyzer
from csi_lab.parser import LEGACY_HEADER
from csi_lab.synthetic_stream import row
from tools import remote_capture


ROOT = Path(__file__).resolve().parents[1]
HEADER = ",".join(LEGACY_HEADER).encode()
# Stands in for the ssh binary: CSI text until it is stopped, or one failure.
FAKE_SSH = """#!{python}
import sys, time
sys.path.insert(0, {root!r})
from csi_lab.parser import LEGACY_HEADER
from csi_lab.synthetic_stream import row
if any(argument == "unreachable-host" for argument in sys.argv):
    print('CSI_REMOTE_EVENT {{"event":"complete","exit_code":2,"error":"RuntimeError: serial_ownership_not_clear"}}', file=sys.stderr)
    raise SystemExit(2)
print(",".join(LEGACY_HEADER), flush=True)
index = 0
while True:
    print(row(index, 1000000 + index * 50000, index / 20), flush=True)
    index += 1
    time.sleep(0.05)
"""


def until(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def line(index, stamp):
    return row(index, stamp, index / 20).encode()


class AnalyzerTests(unittest.TestCase):
    def feed(self, analyzer, start, count, rate=10, first=0):
        for index in range(count):
            analyzer.feed_line(line(first + index, 1_000_000 + (first + index) * 100_000),
                               start + index / rate)

    def test_points_describe_change_and_leave_gaps_instead_of_inventing_values(self):
        analyzer = StreamAnalyzer("rx", synthetic=True)
        analyzer.feed_line(HEADER, 100.0)
        self.feed(analyzer, 100.0, 40)
        self.feed(analyzer, 110.0, 2, first=40)  # Too few for a window.
        analyzer.tick(120.0)
        points = list(analyzer.points)
        self.assertEqual([p["t"] for p in points], [100.0, 102.0, 110.0])
        self.assertIsNone(points[0]["shift"])
        self.assertGreater(points[1]["shift"], 0)
        self.assertGreaterEqual(points[1]["variability"], 0)
        self.assertIsNotNone(points[1]["level"])
        self.assertEqual(len(points[1]["profile"]), 64)
        self.assertEqual((points[2]["reason"], points[2]["level"], points[2]["profile"]),
                         ("insufficient_frames", None, None))
        self.assertNotIn("person", json.dumps(points))

    def test_quality_counts_rejects_drops_watchdog_and_staleness(self):
        analyzer = StreamAnalyzer("rx")
        report = ("I (1) csi_lab: candidates={} emitted={} filtered={} invalid=0 oversized=0 "
                  "queue_drops={} output_errors=0 queued=0")
        data = [HEADER, b"\xff\xfe", report.format(100, 90, 0, 10).encode(), b"CSI_DATA,partial",
                line(0, 1_000_000), report.format(300, 200, 100, 20).encode(),
                b"E (5) task_wdt: Task watchdog got triggered", report.format(1, 1, 0, 0).encode()]
        analyzer.feed_bytes(b"\n".join(data) + b"\nCSI_DATA,unfinished", 200.0)
        quality = analyzer.quality(200.5)
        self.assertEqual((quality["frames"], quality["malformed"], quality["watchdog_events"]), (1, 2, 1))
        self.assertEqual(quality["queue_drop_fraction"], 0.1)  # 10 of 100; the reset is not a rate.
        self.assertFalse(quality["stale"])
        self.assertTrue(analyzer.quality(200.0 + STALE_SECONDS + 1)["stale"])
        self.assertEqual(analyzer.pending, b"CSI_DATA,unfinished")
        analyzer.new_segment()
        self.assertEqual((analyzer.pending, analyzer.counts["frame"]), (b"", 1))


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-console-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        fake = self.root / "bin" / "ssh"
        fake.parent.mkdir()
        fake.write_text(FAKE_SSH.format(python=sys.executable, root=str(ROOT)))
        fake.chmod(0o700)
        environment = patch.dict(os.environ, {"PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"})
        environment.start()
        self.addCleanup(environment.stop)

    def controller(self, *nodes, **options):
        controller = Controller(self.root / "data", list(nodes), min_free_gb=0, **options)
        controller.retry_seconds = 0
        self.addCleanup(controller.shutdown)
        return controller

    def test_real_controller_streams_stops_retains_raw_and_exports(self):
        controller = self.controller(NodeConfig("rx", "ssh", ssh="synthetic-host"))
        store = LabelStore(self.root / "data" / "labels.jsonl")
        controller.start("rx")
        node = controller.node("rx")
        until(lambda: node.snapshot(time.time(), 0)["quality"]["frames"] > 5)
        self.assertEqual(node.status(time.time()), "streaming")
        with self.assertRaisesRegex(ValueError, "already running"):
            controller.start("rx")
        label = store.start("rx", "person_present", "seated", session_id=controller.session_id())
        time.sleep(1.5)
        store.end(label["label_id"])
        time.sleep(0.3)
        controller.stop("rx")
        until(lambda: not node.running)
        self.assertEqual((node.state, node.error), ("stopped", None))
        segment = self.root / "data" / "sessions" / controller.session_id() / "rx" / "seg-0001"
        metadata = json.loads((segment / "capture" / "metadata.json").read_text())
        self.assertEqual((metadata["status"], metadata["label"], metadata["synthetic"]),
                         ("completed", "unlabeled", False))
        self.assertGreater((segment / "capture" / "raw.log").stat().st_size, 0)
        transport = json.loads((segment / "transport.json").read_text())
        self.assertEqual(transport["status"], "interrupted")
        result = export_session(controller.root, controller.session_id(), margin_seconds=0.2, store=store)
        self.assertEqual((result["slices"], result["excluded"]), (1, []))

    def test_failed_transport_is_retried_bounded_and_surfaced(self):
        controller = self.controller(NodeConfig("rx", "ssh", ssh="unreachable-host"))
        controller.start("rx")
        node = controller.node("rx")
        until(lambda: not node.running)
        self.assertEqual((node.state, node.segment), ("failed", 3))
        self.assertIn("serial_ownership_not_clear", node.error)

    def test_segments_roll_over_within_one_session_until_the_time_limit(self):
        controller = self.controller(NodeConfig("syn", "synthetic", rate=50), segment_seconds=1.5)
        controller.start("syn", minutes=0.07)
        node = controller.node("syn")
        until(lambda: not node.running)
        self.assertEqual(node.state, "finished")
        self.assertGreaterEqual(node.segment, 2)
        self.assertEqual(len(controller.sessions()), 1)
        self.assertTrue(node.synthetic)

    def test_controller_arguments_are_accepted_by_the_capture_tool(self):
        config = NodeConfig("pi", "ssh", ssh="10.0.0.1", user="coding", jump="bench", baud=460800,
                            reset="esp32-rts", remote_python="/nix/store/x/bin/python3",
                            device="/dev/serial/by-id/usb-synthetic", known_hosts="/tmp/known hosts")
        with patch.object(capture_control.subprocess, "Popen") as popen:
            capture_control.SSHSegment(config, self.root / "seg-0001", "rec-x", 12.5)
        command = popen.call_args.args[0]
        with patch.object(remote_capture, "run_capture", return_value=0) as run:
            self.assertEqual(remote_capture.main(command[2:]), 0)
        parsed = run.call_args.args[0]
        self.assertEqual((parsed.ssh, parsed.user, parsed.jump, parsed.baud, parsed.reset, parsed.label),
                         ("10.0.0.1", "coding", "bench", 460800, "esp32-rts", "unlabeled"))
        self.assertEqual((parsed.device, str(parsed.known_hosts), parsed.duration),
                         (config.device, config.known_hosts, 12.5))

    def test_start_all_shares_one_session_and_stop_all_stops_every_board(self):
        replay = NodeConfig("old", "replay", path=str(self.root / "missing"))
        controller = Controller(self.root / "all", [
            NodeConfig("a", "synthetic", rate=20), NodeConfig("b", "synthetic", rate=20), replay],
            min_free_gb=0)
        self.addCleanup(controller.shutdown)
        with self.assertRaisesRegex(ValueError, "no capture"):
            controller.stop_all()
        controller.start("a")
        session = controller.session_id()
        controller.start_all()  # joins the board that is already capturing
        a, b, old = controller.nodes.values()
        self.assertTrue(a.running and b.running)
        self.assertFalse(old.running)
        self.assertEqual(controller.session_id(), session)
        self.assertEqual(controller.sessions(), [session])
        with self.assertRaisesRegex(ValueError, "already capturing"):
            controller.start_all()
        controller.stop_all()
        for node in (a, b):
            node.thread.join(20)
        self.assertEqual((a.state, b.state), ("stopped", "stopped"))

    def test_shutdown_refuses_new_captures_and_failed_analysis_stops_the_child(self):
        controller = self.controller(NodeConfig("rx", "ssh", ssh="synthetic-host"))
        with patch.object(StreamAnalyzer, "feed_bytes", side_effect=RuntimeError("synthetic analysis fault")):
            controller.start("rx")
            node = controller.node("rx")
            until(lambda: not node.running)
        self.assertEqual(node.state, "failed")
        segment = self.root / "data" / "sessions" / controller.session_id() / "rx" / "seg-0001"
        until(lambda: (segment / "transport.json").exists())
        controller.shutdown()
        with self.assertRaisesRegex(ValueError, "shutting down"):
            controller.start("rx")

    def test_invalid_node_configuration_is_rejected(self):
        for bad in ({"id": "../x", "transport": "synthetic"}, {"id": "a", "transport": "usbip"},
                    {"id": "a", "transport": "ssh"}, {"id": "a", "transport": "replay"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                NodeConfig(**bad)
        path = self.root / "nodes.json"
        path.write_text('{"nodes":[{"id":"a","transport":"synthetic","password":"x"}]}')
        with self.assertRaisesRegex(ValueError, "unsupported node setting"):
            capture_control.load_nodes(path)

    def test_a_disconnected_receiver_is_noticed_without_any_serial_data(self):
        read, write = os.pipe()
        self.addCleanup(os.close, write)
        self.assertFalse(remote_capture.output_closed(write))
        os.close(read)
        self.assertTrue(remote_capture.output_closed(write))


class ShutdownTests(unittest.TestCase):
    def test_a_burst_of_stop_signals_still_exits(self):
        # `timeout`, a second Ctrl-C and supervisors can signal twice in quick succession.
        for attempt in range(8):
            with tempfile.TemporaryDirectory() as directory:
                process = subprocess.Popen(
                    [sys.executable, "-u", "-m", "csi_lab.console", "serve", "--demo", "--data", directory,
                     "--port", "0", "--min-free-gb", "0"],
                    cwd=Path(__file__).resolve().parents[1], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                try:
                    self.assertIn(b"CSI Lab console", process.stdout.readline())
                    time.sleep(0.05)
                    for _ in range(2000):
                        if process.poll() is not None:
                            break
                        process.send_signal(signal.SIGTERM)
                    try:
                        process.wait(15)
                    except subprocess.TimeoutExpired:
                        self.fail(f"console hung on attempt {attempt + 1}")
                finally:
                    process.kill()
                    process.wait()
                    process.stdout.close()


class VersionTests(unittest.TestCase):
    def test_the_package_and_project_versions_agree_and_are_semantic(self):
        project = Path(__file__).resolve().parents[1] / "pyproject.toml"
        declared = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
        self.assertEqual(csi_lab.__version__, declared)
        self.assertRegex(declared, r"^\d+\.\d+\.\d+$")


class HTTPTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-http-test-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        controller = Controller(root, [NodeConfig("rx", "synthetic"),
                                       NodeConfig("old", "replay", path=str(root / "none"))], min_free_gb=0)
        self.addCleanup(controller.shutdown)
        self.app = console.Console(controller, LabelStore(root / "labels.jsonl"))
        self.server = console.Server(("127.0.0.1", 0), self.app, {"console.example"})
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def request(self, method, path, body=None, headers=None, host=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        sent = {"Host": host or f"127.0.0.1:{self.port}"}
        if method == "POST":
            sent.update({"X-CSI-Console": "1", "Content-Type": "application/json"})
        sent.update(headers or {})
        connection.request(method, path, None if body is None else json.dumps(body),
                           {k: v for k, v in sent.items() if v is not None})
        response = connection.getresponse()
        data = response.read()
        return response.status, dict(response.getheaders()), data

    def test_pages_state_and_policy(self):
        status, headers, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertLess(page.index(b'type="importmap"'), page.index(b'src="/agentation.js"'))
        self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
        self.assertRegex(headers["Content-Security-Policy"], r"'sha256-[A-Za-z0-9+/]+=*'")
        for path in ("/app.js", "/app.css", "/agentation.js"):
            self.assertEqual(self.request("GET", path)[0], 200)
        status, headers, data = self.request("GET", "/api/state")
        state = json.loads(data)
        self.assertEqual([n["person_presence"] for n in state["nodes"]], ["unknown", "unknown"])
        self.assertEqual((state["labels"], headers["Cache-Control"]), ([], "no-store"))
        for path in ("/../labels.jsonl", "/web/app.js", "/labels.jsonl", "/api/nothing"):
            self.assertEqual(self.request("GET", path)[0], 404, path)
        self.assertEqual(self.request("GET", "/api/state?since=x")[0], 400)

    def test_foreign_hosts_origins_and_simple_posts_are_refused(self):
        body = {"node": "rx", "presence": "unknown"}
        self.assertEqual(self.request("GET", "/api/state", host=f"attacker.example:{self.port}")[0], 403)
        for headers, host in (({"X-CSI-Console": None}, None), ({"Origin": "http://attacker.example"}, None),
                              (None, f"attacker.example:{self.port}")):
            self.assertEqual(self.request("POST", "/api/labels/start", body, headers, host)[0], 403)
        self.assertEqual(self.app.store.labels, {})
        status, _, _ = self.request("POST", "/api/labels/start", body,
                                    {"Origin": f"http://console.example:{self.port}"},
                                    f"console.example:{self.port}")
        self.assertEqual(status, 200)

    def test_label_api_errors_change_nothing_and_replay_cannot_be_labelled(self):
        for path, body in (("/api/labels/start", {"node": "rx", "presence": "empty"}),
                           ("/api/labels/start", {"node": "nope", "presence": "unknown"}),
                           ("/api/labels/start", {"node": "old", "presence": "unknown"}),
                           ("/api/labels/end", {"label_id": "nope"}), ("/api/labels/undo", {}),
                           ("/api/capture/stop", {"node": "rx"}), ("/api/export", {"session_id": "../x"}),
                           ("/api/labels/start", ["not an object"])):
            status, _, data = self.request("POST", path, body)
            self.assertEqual(status, 400, (path, data))
            self.assertIn("error", json.loads(data))
        self.assertEqual(self.request("POST", "/api/nothing", {})[0], 404)
        self.assertEqual(self.app.store.labels, {})
        status, _, data = self.request("POST", "/api/labels/start",
                                       {"node": "rx", "presence": "empty", "confirmed_empty": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(data)["result"]["synthetic"])
        _, headers, data = self.request("GET", "/api/labels.json")
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(len(json.loads(data)["audit"]), 1)

    def test_tailnet_callers_need_an_allowed_signed_in_user(self):
        identities = {
            "100.64.0.1": {"Node": {}, "UserProfile": {"LoginName": "operator@example.com"}},
            "100.64.0.2": {"Node": {}, "UserProfile": {"LoginName": "guest@example.com"}},
            "100.64.0.3": {"Node": {"Tags": ["tag:worker"]}, "UserProfile": {"LoginName": "operator@example.com"}},
        }
        users = console.TailnetUsers({"operator@example.com"}, lookup=lambda a: identities[a])
        self.assertEqual([users.allowed(a) for a in sorted(identities)], [True, False, False])
        self.assertFalse(users.allowed("100.64.0.9"))  # Lookup failure fails closed.
        self.assertFalse(console.TailnetUsers(lookup=lambda a: identities[a]).allowed("100.64.0.1"))
        with patch.object(console.Handler, "peer_allowed", return_value=False):
            self.assertEqual(self.request("GET", "/api/state")[0], 403)
            self.assertEqual(self.request("POST", "/api/labels/start",
                                          {"node": "rx", "presence": "unknown"})[0], 403)
        self.assertEqual(self.app.store.labels, {})

    def test_a_point_closed_while_nodes_are_read_is_sent_next_time(self):
        analyzer = self.app.controller.node("rx").analyzer
        first = self.app.state()
        analyzer.feed_line(HEADER, 10.0)
        analyzer.feed_line(line(0, 1_000_000), 10.0)
        node = self.app.controller.node("old")
        original = node.snapshot

        def close_other_node_midway(*args):
            analyzer.tick(10.0 + 2 * BUCKET_SECONDS)  # "rx" was already read.
            return original(*args)

        with patch.object(node, "snapshot", side_effect=close_other_node_midway):
            during = self.app.state(first["cursor"])
        self.assertEqual(during["nodes"][0]["points"], [])
        self.assertEqual(len(self.app.state(during["cursor"])["nodes"][0]["points"]), 1)

    def test_state_returns_only_newer_points(self):
        analyzer = self.app.controller.node("rx").analyzer
        analyzer.feed_line(HEADER, 10.0)
        analyzer.feed_line(line(0, 1_000_000), 10.0)
        analyzer.tick(10.0 + 2 * BUCKET_SECONDS)
        [point] = self.app.state()["nodes"][0]["points"]
        self.assertEqual(self.app.state(point["seq"])["nodes"][0]["points"], [])


if __name__ == "__main__":
    unittest.main()
