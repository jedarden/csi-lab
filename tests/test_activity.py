"""Activity scores for stored sessions, and the endpoint that serves them. Synthetic data only."""

from datetime import datetime, timedelta, timezone
import http.client
import json
from pathlib import Path
import random
import statistics
import tempfile
import threading
import time
import unittest

from csi_lab import activity, console, storage
from csi_lab.capture_control import Controller, NodeConfig
from csi_lab.labels import LabelStore
from csi_lab.parser import CSIParser, LEGACY_HEADER
from csi_lab.synthetic_stream import row

BASE = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
SECONDS = 120


def write_board(session: Path, node: str, sources, *, bursts=None, stale_start=0.0):
    """One segment, twenty frames a second, one fixed transmitter per entry of ``sources``.

    ``bursts`` maps a source index to (from, to) seconds in which its amplitude jitters hard.
    """
    parser = CSIParser()
    parser.parse(",".join(LEGACY_HEADER))
    capture = session / node / "seg-0001" / "capture"
    capture.mkdir(parents=True)
    bursts = bursts or {}
    generator = random.Random(7)
    lines = []
    for index in range(SECONDS * 20):
        seconds = index / 20
        source_index = index % len(sources)
        frame = parser.parse(row(index, 1_000_000 + index * 50_000, 0)).frame
        frame["source"] = {**frame["source"], "mac": sources[source_index]}
        burst = any(a <= seconds < b for a, b in bursts.get(source_index, ()))
        spread = 0.45 if burst else 0.03
        values = [max(-120, min(120, round(v * (1 + generator.uniform(-spread, spread))))) for v in frame["csi"]]
        frame["csi"] = values
        at = BASE + timedelta(seconds=seconds - stale_start)
        lines.append(json.dumps({"schema_version": 1, "line_number": index + 2, "host_received_at": at.isoformat(),
                                 "node": node, "session": session.name, "label": "unlabeled", "synthetic": True,
                                 **frame}) + "\n")
    (capture / "frames.jsonl").write_text("".join(lines))
    (capture / "metadata.json").write_text(json.dumps(
        {"session": session.name, "node": node, "synthetic": True, "status": "completed",
         "label": "unlabeled", "counts": {"frame": len(lines), "malformed": 0}}))


def at_second(result, board, seconds):
    wanted = (BASE + timedelta(seconds=seconds)).timestamp()
    return next(row for row in result["boards"][board]["series"] if row[0] <= wanted < row[0] + result["step_seconds"])


class ScoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-activity-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.session = self.root / "sessions" / "rec-test"
        self.session.mkdir(parents=True)
        (self.session / "session.json").write_text(json.dumps(
            {"nodes": [{"id": "a", "room": "office"}, {"id": "b", "room": "closet"}]}))

    def test_a_burst_scores_high_and_quiet_stays_near_zero(self):
        write_board(self.session, "a", ["02:00:00:00:00:01"], bursts={0: [(60, 80)]})
        result = activity.replay(self.session)
        quiet = [r[1] for r in result["boards"]["a"]["series"] if r[0] < (BASE + timedelta(seconds=50)).timestamp()]
        self.assertLess(abs(statistics.median(quiet)), 1.0)
        self.assertGreater(at_second(result, "a", 70)[1], 4)
        self.assertEqual(result["boards"]["a"]["room"], "office")

    def test_one_transmitter_changing_alone_does_not_move_a_board_that_hears_three(self):
        write_board(self.session, "a", ["02:00:00:00:00:01", "02:00:00:00:00:02", "02:00:00:00:00:03"],
                    bursts={0: [(60, 80)]})
        result = activity.replay(self.session)
        self.assertEqual(result["boards"]["a"]["links"], 3)
        self.assertLess(at_second(result, "a", 70)[1], 2)

    def test_all_transmitters_changing_together_moves_the_board(self):
        write_board(self.session, "a", ["02:00:00:00:00:01", "02:00:00:00:00:02", "02:00:00:00:00:03"],
                    bursts={i: [(60, 80)] for i in range(3)})
        result = activity.replay(self.session)
        self.assertGreater(at_second(result, "a", 70)[1], 4)

    def test_times_follow_the_last_frame_when_a_segment_opens_with_old_frames(self):
        # The last frame arrived at BASE+120 s; the first frames were delivered late, in a burst.
        write_board(self.session, "a", ["02:00:00:00:00:01"], bursts={0: [(60, 80)]})
        path = self.session / "a" / "seg-0001" / "capture" / "frames.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for item in rows[:200]:  # Ten seconds of old frames, all stamped as arriving at once.
            item["host_received_at"] = rows[199]["host_received_at"]
        path.write_text("".join(json.dumps(item) + "\n" for item in rows))
        result = activity.replay(self.session)
        self.assertGreater(at_second(result, "a", 70)[1], 4)

    def test_a_board_with_too_few_windows_is_left_out(self):
        write_board(self.session, "a", ["02:00:00:00:00:01"])
        write_board(self.session, "b", ["02:00:00:00:00:09"])
        path = self.session / "b" / "seg-0001" / "capture" / "frames.jsonl"
        path.write_text("".join(path.read_text().splitlines(True)[:200]))
        self.assertEqual(sorted(activity.replay(self.session)["boards"]), ["a"])

    def test_a_compressed_segment_scores_the_same(self):
        write_board(self.session, "a", ["02:00:00:00:00:01"], bursts={0: [(60, 80)]})
        plain = activity.replay(self.session)
        storage.compress_file(self.session / "a" / "seg-0001" / "capture" / "frames.jsonl")
        self.assertEqual(activity.replay(self.session), plain)

    def test_the_cache_is_private_and_reused(self):
        write_board(self.session, "a", ["02:00:00:00:00:01"])
        first = activity.cached(self.root, "rec-test")
        path = self.root / "activity" / "rec-test.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        (self.session / "a" / "seg-0001" / "capture" / "frames.jsonl").unlink()
        self.assertEqual(activity.cached(self.root, "rec-test"), first)

    def test_a_session_still_recording_is_not_cached(self):
        write_board(self.session, "a", ["02:00:00:00:00:01"])
        activity.cached(self.root, "rec-test", running=True)
        self.assertFalse((self.root / "activity").exists())


class EndpointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-activity-http-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        controller = Controller(self.root, [NodeConfig("rx", "synthetic")], min_free_gb=0)
        self.addCleanup(controller.shutdown)
        self.app = console.Console(controller, LabelStore(self.root / "labels.jsonl"))
        self.server = console.Server(("127.0.0.1", 0), self.app, {"console.example"})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def get(self, path):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_an_unknown_session_and_a_path_trick_are_refused(self):
        for session in ("rec-missing", "../../etc", ""):
            status, body = self.get(f"/api/activity?session={session}")
            self.assertEqual(status, 400, session)
            self.assertIn("no such recording session", body["error"])

    def test_a_stored_session_is_prepared_in_the_background_then_served(self):
        session = self.root / "sessions" / "rec-stored"
        session.mkdir(parents=True)
        write_board(session, "rx", ["02:00:00:00:00:01"], bursts={0: [(60, 80)]})
        deadline = time.monotonic() + 30
        while True:
            status, body = self.get("/api/activity?session=rec-stored")
            self.assertEqual(status, 200)
            if body["status"] != "computing":
                break
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.2)
        self.assertEqual(body["status"], "ready")
        self.assertIn("rx", body["boards"])
        self.assertIn("Not a person detector", body["meaning"])

    def test_the_page_and_script_are_served_and_say_what_a_particle_means(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        for path in ("/", "/activity.js"):
            connection.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
            response = connection.getresponse()
            data = response.read().decode()
            self.assertEqual(response.status, 200, path)
        connection.request("GET", "/", headers={"Host": f"127.0.0.1:{self.port}"})
        page = connection.getresponse().read().decode()
        self.assertIn("It is not where a person is", page)
        self.assertIn('id="activity-canvas"', page)


if __name__ == "__main__":
    unittest.main()
