"""Synthetic operator-label and export contracts, never hardware or sensing evidence."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest.mock import patch

from csi_lab import presence, storage
from csi_lab.export import export_session
from csi_lab.labels import LabelError, LabelStore, iso
from csi_lab.synthetic_stream import row
from csi_lab.parser import CSIParser, LEGACY_HEADER


BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.now = BASE

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)
        return self.now


class LabelCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="csi-labels-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.clock = Clock()
        self.store = LabelStore(self.root / "labels.jsonl", clock=self.clock)

    def reload(self):
        return LabelStore(self.root / "labels.jsonl", clock=self.clock)


class RoomReportTests(LabelCase):
    def state(self, node):
        return sorted((r["presence"], r["status"], r["end_at"] is None)
                      for r in self.store.labels.values() if r["node"] == node)

    def undo(self):
        self.store.undo(self.store.snapshot()["undo"]["action_id"])

    def test_one_report_covers_every_board_and_acts_as_one(self):
        first = self.store.start(["a", "b"], "person_present", "seated", room="synthetic room")
        self.clock.advance(5)
        self.assertEqual(self.store.start(["a", "b"], "person_present", "seated")["label_id"], first["label_id"])
        self.assertEqual(len(self.store.labels), 2)
        self.assertEqual({(r["group_id"], r["room"]) for r in self.store.labels.values()},
                         {(first["group_id"], "synthetic room")})
        self.store.end(first["label_id"])
        for node in ("a", "b"):
            self.assertEqual(self.state(node), [("person_present", "active", False)])
        self.undo()
        self.assertEqual(self.state("b"), [("person_present", "active", True)])
        self.store.correct(first["label_id"], self.store.labels[first["label_id"]]["revision"],
                           {"posture": "still"}, "synthetic")
        self.assertEqual({r["posture"] for r in self.store.labels.values()}, {"still"})
        self.store.void(first["label_id"], "synthetic")
        self.assertEqual({r["status"] for r in self.store.labels.values()}, {"void"})
        self.assertEqual(len(self.reload().labels), 2)

    def test_replacing_part_of_a_group_ends_all_of_it(self):
        self.store.start(["a", "b"], "unknown")
        self.clock.advance(5)
        self.store.start("a", "person_present", "moving")
        self.assertIsNone(self.store.open_label("b"))
        self.undo()
        self.assertIsNotNone(self.store.open_label("b"))

    def test_past_intervals_are_marked_without_replacing_anything(self):
        live = self.store.start(["a", "b"], "person_present", "seated")
        self.clock.advance(60)
        span = lambda start, end: {"start_at": iso(BASE + timedelta(seconds=start)),
                                   "end_at": iso(BASE + timedelta(seconds=end))}
        with self.assertRaisesRegex(LabelError, "already has a report"):
            self.store.add(["a", "b"], "unknown", **span(-30, 10))
        with self.assertRaisesRegex(LabelError, "future"):
            self.store.add("c", "unknown", **span(10, 600))
        with self.assertRaisesRegex(LabelError, "after start"):
            self.store.add("c", "unknown", **span(10, 10))
        with self.assertRaisesRegex(LabelError, "explicit confirmation"):
            self.store.add(["a", "b"], "empty", **span(-60, -30))
        self.assertEqual(len(self.store.labels), 2)
        past = self.store.add(["a", "b"], "empty", confirmed_empty=True, **span(-60, -30))
        self.assertEqual(past["provenance"]["kind"], "operator_retrospective")
        self.assertEqual(past["end_at"], iso(BASE - timedelta(seconds=30)))
        self.assertEqual(len(self.store.labels), 4)
        self.assertIsNone(self.store.labels[live["label_id"]]["end_at"])
        self.clock.advance(3600)
        self.undo()  # Withdrawing an added interval is safe at any time.
        self.assertEqual({r["status"] for r in self.store.labels.values() if r["presence"] == "empty"}, {"void"})


class StoreTests(LabelCase):
    def undo(self):
        return self.store.undo(self.store.snapshot()["undo"]["action_id"])

    def test_undo_acts_only_on_the_change_the_operator_saw(self):
        self.store.start("a", "unknown")
        seen = self.store.snapshot()["undo"]["action_id"]
        other = self.store.start("b", "unknown")
        with self.assertRaisesRegex(LabelError, "no longer the one shown"):
            self.store.undo(seen)
        self.assertEqual(self.store.labels[other["label_id"]]["status"], "active")
        latest = self.store.snapshot()["undo"]["action_id"]
        self.store.undo(latest)
        with self.assertRaises(LabelError):  # A double click undoes one thing.
            self.store.undo(latest)

    def test_late_undo_cannot_claim_the_time_since(self):
        label = self.store.start("rx", "person_present", "seated")
        self.clock.advance(10)
        self.store.end(label["label_id"])
        self.clock.advance(8 * 3600)
        with self.assertRaisesRegex(LabelError, "all the time since"):
            self.undo()
        self.assertIsNotNone(self.store.labels[label["label_id"]]["end_at"])
        later = self.store.start("rx", "unknown")
        self.clock.advance(3600)
        self.undo()  # Withdrawing a report claims nothing new, however late.
        self.assertEqual(self.store.labels[later["label_id"]]["status"], "void")

    def test_failed_append_leaves_the_log_loadable(self):
        self.store.start("rx", "unknown")
        before = (self.root / "labels.jsonl").read_bytes()
        real = os.write

        def full_disk(descriptor, data):
            real(descriptor, bytes(data[:7]))
            raise OSError(28, "No space left on device")

        with patch("csi_lab.labels.os.write", side_effect=full_disk), self.assertRaises(OSError):
            self.store.start("rx", "person_present", "still")
        self.assertEqual((self.root / "labels.jsonl").read_bytes(), before)
        self.store.start("rx", "person_present", "still")
        self.assertEqual(len(self.reload().labels), 2)

    def test_read_only_load_leaves_a_write_in_progress_alone(self):
        self.store.start("rx", "unknown")
        path = self.root / "labels.jsonl"
        with path.open("ab") as output:
            output.write(b'{"half')
        before = path.read_bytes()
        reader = LabelStore(path, read_only=True)
        self.assertEqual((len(reader.labels), path.read_bytes()), (1, before))
        with self.assertRaisesRegex(LabelError, "read-only"):
            reader.start("rx", "person_present", "still")

    def test_adding_nothing_new_does_not_split_a_noted_report(self):
        noted = self.store.start("rx", "person_present", "seated", note="by the desk")
        self.clock.advance(5)
        self.assertEqual(self.store.start("rx", "person_present", "seated")["label_id"], noted["label_id"])

    def test_new_posture_closes_previous_and_end_is_explicit(self):
        first = self.store.start("rx", "person_present", "seated")
        self.assertIsNone(first["end_at"])
        self.clock.advance(30)
        second = self.store.start("rx", "person_present", "standing")
        self.assertEqual(self.store.labels[first["label_id"]]["end_at"], second["start_at"])
        self.clock.advance(5)
        ended = self.store.end(second["label_id"])
        self.assertEqual(ended["end_at"], iso(self.clock()))
        with self.assertRaises(LabelError):
            self.store.end(second["label_id"])
        self.assertEqual(stat.S_IMODE((self.root / "labels.jsonl").stat().st_mode), 0o600)

    def test_repeated_click_is_one_report(self):
        first = self.store.start("rx", "person_present", "seated")
        self.clock.advance(2)
        self.assertEqual(self.store.start("rx", "person_present", "seated")["label_id"], first["label_id"])
        self.assertEqual(len(self.store.labels), 1)

    def test_empty_needs_explicit_confirmation_and_claims_are_strict(self):
        for confirmed in (False, None, "yes", 1):
            with self.assertRaises(LabelError):
                self.store.start("rx", "empty", confirmed_empty=confirmed)
        for presence_value, posture in (("empty", "seated"), ("unknown", "still"), ("nobody", None),
                                        ("person_present", "floating"), (None, None)):
            with self.assertRaises(LabelError):
                self.store.start("rx", presence_value, posture, confirmed_empty=True)
        self.assertEqual(self.store.labels, {})
        self.assertFalse((self.root / "labels.jsonl").exists())
        self.assertTrue(self.store.start("rx", "empty", confirmed_empty=True)["confirmed_empty"])

    def test_correction_requires_reason_revision_and_consistent_times(self):
        label = self.store.start("rx", "person_present", "seated")
        self.clock.advance(60)
        label = self.store.end(label["label_id"])
        identifier, revision = label["label_id"], label["revision"]
        for changes, reason, based_on in (
                ({"posture": "still"}, "", revision), ({"posture": "still"}, "why", revision - 1),
                ({"end_at": iso(BASE - timedelta(seconds=1))}, "why", revision),
                ({"start_at": iso(self.clock() + timedelta(seconds=60))}, "why", revision),
                ({"presence": "empty"}, "why", revision), ({"node": "other"}, "why", revision),
                ({"end_at": None}, "why", revision), ({"start_at": "2026-01-01T00:00:00"}, "why", revision)):
            with self.subTest(changes=changes, reason=reason), self.assertRaises(LabelError):
                self.store.correct(identifier, based_on, changes, reason)
        fixed = self.store.correct(identifier, revision, {"start_at": iso(BASE - timedelta(seconds=30)),
                                                          "posture": "still"}, "clicked late")
        self.assertEqual(fixed["posture"], "still")
        self.assertTrue(fixed["provenance"]["times_corrected"])
        empty = self.store.correct(identifier, fixed["revision"],
                                   {"presence": "empty", "confirmed_empty": True}, "wrong button")
        self.assertIsNone(empty["posture"])

    def test_intervals_on_one_node_cannot_overlap(self):
        first = self.store.start("rx", "person_present", "seated")
        self.clock.advance(10)
        self.store.end(first["label_id"])
        self.clock.advance(10)
        second = self.store.start("rx", "unknown")
        with self.assertRaisesRegex(LabelError, "overlaps"):
            self.store.correct(second["label_id"], 1, {"start_at": iso(BASE + timedelta(seconds=5))}, "r")
        self.store.start("other-node", "unknown")  # Rooms are independent.

    def test_undo_walks_back_without_rewriting_history(self):
        first = self.store.start("rx", "person_present", "seated")
        self.clock.advance(5)
        second = self.store.start("rx", "person_present", "moving")
        history = (self.root / "labels.jsonl").read_bytes()
        self.undo()
        self.assertEqual(self.store.labels[second["label_id"]]["status"], "void")
        self.assertIsNone(self.store.labels[first["label_id"]]["end_at"])
        self.store.void(first["label_id"], "not true")
        self.undo()
        self.assertEqual(self.store.labels[first["label_id"]]["status"], "active")
        self.undo()  # The original start.
        self.assertEqual({r["status"] for r in self.store.labels.values()}, {"void"})
        with self.assertRaisesRegex(LabelError, "nothing to undo"):
            self.store.undo("anything")
        self.assertTrue((self.root / "labels.jsonl").read_bytes().startswith(history))
        reloaded = self.reload()
        self.assertEqual(reloaded.snapshot(), self.store.snapshot())

    def test_torn_final_write_is_kept_aside_and_damage_refuses_to_load(self):
        self.store.start("rx", "unknown")
        path = self.root / "labels.jsonl"
        with path.open("ab") as output:
            output.write(b'{"torn')
        reloaded = self.reload()
        self.assertEqual(len(reloaded.labels), 1)
        self.assertEqual([p.read_bytes() for p in self.root.glob("labels.jsonl.torn-*")], [b'{"torn'])
        reloaded.start("rx", "person_present", "still")
        self.assertEqual(len(self.reload().labels), 2)
        path.write_bytes(b"garbage\n" + path.read_bytes())
        with self.assertRaisesRegex(LabelError, "damaged"):
            self.reload()

    def statement(self, **overrides):
        value = {"statement": "SYNTHETIC: I am seated near rx", "node": "rx", "presence": "person_present",
                 "posture": "seated", "spatial_relation": "closest", "observed_at": None,
                 "recorded_at": iso(BASE - timedelta(hours=1)), **overrides}
        path = self.root / "statement.json"
        path.write_text(json.dumps(value))
        return path

    def test_statement_stays_a_draft_until_confirmed_and_is_never_backdated(self):
        draft = self.store.import_draft(self.statement())
        self.assertEqual((draft["status"], draft["observed_at"]), ("pending", None))
        self.assertEqual(self.store.labels, {})
        self.assertIsNone(self.store.snapshot()["undo"])  # Importing is not an operator action.
        self.assertEqual(self.store.import_draft(self.statement()), draft)
        for answer in (False, None, "true"):
            with self.assertRaises(LabelError):
                self.store.confirm_draft(draft["draft_id"], still_true=answer)
        label = self.store.confirm_draft(draft["draft_id"], still_true=True)
        self.assertEqual(label["start_at"], iso(self.clock()))
        self.assertIsNone(label["end_at"])
        self.assertEqual(label["provenance"]["kind"], "operator_confirmed_statement")
        self.assertEqual(self.store.drafts[draft["draft_id"]]["status"], "confirmed")
        self.store.undo(self.store.snapshot()["undo"]["action_id"])
        self.assertEqual(self.store.drafts[draft["draft_id"]]["status"], "pending")

    def test_statement_cannot_confirm_empty(self):
        draft = self.store.import_draft(self.statement(presence="empty", posture=None))
        with self.assertRaisesRegex(LabelError, "empty"):
            self.store.confirm_draft(draft["draft_id"], still_true=True)
        self.store.dismiss_draft(draft["draft_id"])
        self.assertEqual(self.store.labels, {})


class ExportTests(LabelCase):
    session = "rec-synthetic-1"

    def segment(self, node="rx", name="seg-0001", seconds=60, status="completed", offset=0):
        """A stored synthetic segment with one frame per second from BASE+offset."""
        capture = self.root / "sessions" / self.session / node / name / "capture"
        capture.mkdir(parents=True)
        parser = CSIParser()
        parser.parse(",".join(LEGACY_HEADER))
        lines = []
        for index in range(seconds):
            frame = parser.parse(row(index, 1_000_000 + index * 100_000, index)).frame
            lines.append(json.dumps({"schema_version": 1, "line_number": index + 2,
                                     "host_received_at": (BASE + timedelta(seconds=offset + index)).isoformat(),
                                     "node": node, "session": self.session, "label": "unlabeled",
                                     "synthetic": True, **frame}) + "\n")
        (capture / "frames.jsonl").write_text("".join(lines))
        (capture / "metadata.json").write_text(json.dumps(
            {"session": self.session, "node": node, "synthetic": True, "status": status,
             "label": "unlabeled", "counts": {"frame": seconds, "malformed": 0}}))
        return capture

    def interval(self, start, end, presence_value="person_present", posture="seated", node="rx"):
        self.clock.now = BASE + timedelta(seconds=start)
        label = self.store.start(node, presence_value, posture if presence_value == "person_present" else None,
                                 confirmed_empty=presence_value == "empty")
        if end is not None:
            self.clock.now = BASE + timedelta(seconds=end)
            label = self.store.end(label["label_id"])
        return label

    def digest(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (self.root / "sessions").rglob("*") if p.is_file()}

    def test_export_of_a_compressed_segment_matches_the_plain_one(self):
        capture = self.segment()
        self.interval(10, 30)
        plain = export_session(self.root, self.session, store=self.store)
        before = (capture / "frames.jsonl").read_bytes()
        storage.compress_capture(capture, now=time.time() + 600)
        self.assertFalse((capture / "frames.jsonl").exists())
        packed = export_session(self.root, self.session, store=self.store)
        [a], [b] = plain["manifest"]["slices"], packed["manifest"]["slices"]
        self.assertEqual((a["frames"], a["capture_sha256"]), (b["frames"], b["capture_sha256"]))
        read = lambda result, piece: json.loads((Path(result["path"]) / piece["path"] / "metadata.json").read_text())
        self.assertEqual(read(plain, a)["derived_from"]["frames_sha256"],
                         read(packed, b)["derived_from"]["frames_sha256"])
        self.assertEqual((Path(plain["path"]) / a["path"] / "frames.jsonl").read_bytes(),
                         (Path(packed["path"]) / b["path"] / "frames.jsonl").read_bytes())
        self.assertEqual(storage.open_binary(capture / "frames.jsonl").read(), before)

    def test_margins_exclusions_and_untouched_originals(self):
        capture = self.segment()
        kept = self.interval(10, 30)
        short = self.interval(31, 39, posture="moving")
        voided = self.interval(40, 55, posture="standing")
        self.store.void(voided["label_id"], "synthetic")
        still_open = self.interval(56, None, "unknown")
        before = self.digest()
        result = export_session(self.root, self.session, store=self.store)
        self.assertEqual(self.digest(), before)
        reasons = {e["label_id"]: e["reason"] for e in result["excluded"]}
        self.assertEqual(reasons, {short["label_id"]: "shorter_than_transition_margins",
                                   voided["label_id"]: "voided",
                                   still_open["label_id"]: "still_open_end_it_before_export"})
        [piece] = result["manifest"]["slices"]
        self.assertEqual((piece["label_id"], piece["frames"]), (kept["label_id"], 11))  # seconds 15..25
        target = Path(result["path"]) / piece["path"]
        original = (capture / "frames.jsonl").read_bytes().splitlines(keepends=True)
        self.assertEqual((target / "frames.jsonl").read_bytes(), b"".join(original[15:26]))
        self.assertEqual(stat.S_IMODE((target / "frames.jsonl").stat().st_mode), 0o600)
        self.assertEqual(result["manifest"]["clock"]["transition_margin_s"], 5.0)
        self.assertTrue(result["manifest"]["audit"])
        features = presence.extract(target)
        self.assertEqual((features["session"], features["capture_label"], features["person_presence"]),
                         (self.session, "person_present:seated", "unknown"))
        self.assertEqual((features["accepted_frames"], features["capture_sha256"]),
                         (11, piece["capture_sha256"]))

    def test_running_segment_and_other_sessions_are_not_exported(self):
        self.segment(status="running")
        running = self.interval(10, 30, "empty")
        elsewhere = self.interval(500, 600)
        result = export_session(self.root, self.session, store=self.store)
        self.assertEqual(result["slices"], 0)
        self.assertEqual([(e["label_id"], e["reason"]) for e in result["excluded"]],
                         [(running["label_id"], "segment_not_completed")])
        self.assertNotIn(elsewhere["label_id"], [r["label_id"] for r in result["manifest"]["labels"]])

    def test_interval_spanning_segments_gets_one_slice_each_in_one_session(self):
        self.segment(seconds=20)
        self.segment(name="seg-0002", seconds=20, offset=22)
        label = self.interval(0, 40, "empty")
        result = export_session(self.root, self.session, margin_seconds=2, store=self.store)
        self.assertEqual({s["session"] for s in result["manifest"]["slices"]}, {self.session})
        self.assertEqual([s["frames"] for s in result["manifest"]["slices"]], [18, 17])
        self.assertTrue(all(s["confirmed_empty"] and s["label_id"] == label["label_id"]
                            for s in result["manifest"]["slices"]))

    def test_session_identifier_cannot_escape_the_data_root(self):
        for identifier in ("", "../x", "a/b", ".hidden", "missing"):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                export_session(self.root, identifier, store=self.store)


if __name__ == "__main__":
    unittest.main()
