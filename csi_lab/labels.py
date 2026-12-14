"""Append-only operator labels with provenance. Nothing here reads CSI.

Every change is one JSON line holding before/after snapshots of the records it
touched, so correction and undo add history and never rewrite it. Labels are
what an operator reported; no algorithm output can create, extend or end one.

One report can cover several nodes (the boards in one room). Each node gets its
own label, the labels share a ``group_id``, and every later operation on one of
them applies to all of them in a single action.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import threading
import uuid


PRESENCE = ("person_present", "empty", "unknown")
POSTURES = ("seated", "standing", "still", "moving", "unspecified")
CLOCK_BASIS = "console_host_utc"
# Declared before any analysis: click reaction, browser round trip and USB/SSH
# ingestion are not measured, so export trims this much from both ends.
TRANSITION_MARGIN_SECONDS = 5.0
FUTURE_TOLERANCE_SECONDS = 2.0
NOTE_LIMIT = 500
# Longer than this and reopening an interval would claim time nobody watched.
REOPEN_WINDOW_SECONDS = 60.0


class LabelError(ValueError):
    """An operator request that is refused without changing any state."""


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(value) -> datetime:
    if not isinstance(value, str):
        raise LabelError("time must be an ISO 8601 string with a timezone")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise LabelError("time must be an ISO 8601 string with a timezone") from None
    if moment.tzinfo is None:
        raise LabelError("time needs an explicit timezone")
    return moment.astimezone(timezone.utc)


def _text(value, field, limit=NOTE_LIMIT, required=False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        raise LabelError(f"{field} must be text of at most {limit} characters")
    value = value.strip()
    if required and not value:
        raise LabelError(f"{field} is required")
    return value


def _claim(presence, posture, confirmed_empty):
    """Validate what is being asserted. Empty must be explicitly confirmed."""
    if presence not in PRESENCE:
        raise LabelError("presence must be person_present, empty or unknown")
    if presence == "person_present":
        posture = posture or "unspecified"
        if posture not in POSTURES:
            raise LabelError("posture must be seated, standing, still, moving or unspecified")
        return posture, False
    if posture:
        raise LabelError("posture applies only to person_present")
    if presence == "empty":
        if confirmed_empty is not True:
            raise LabelError("empty requires explicit confirmation that no person or pet is in the room")
        return None, True
    return None, False


class LabelStore:
    def __init__(self, path: Path, clock=None, read_only=False):
        self.path = Path(path)
        self.read_only = read_only
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = threading.RLock()
        self.labels: dict[str, dict] = {}
        self.drafts: dict[str, dict] = {}
        self.actions: list[dict] = []
        self._undone: set[str] = set()
        self._load()

    # Persistence ---------------------------------------------------------
    def _load(self):
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        complete, _, partial = data.rpartition(b"\n")
        for number, line in enumerate(complete.split(b"\n") if complete else [], 1):
            try:
                action = json.loads(line)
                self._apply(action)
            except (ValueError, KeyError, TypeError):
                # Losing operator truth silently is worse than refusing to start.
                raise LabelError(f"label log is damaged at line {number}: {self.path}") from None
        if partial and not self.read_only:  # A reader must not touch a write in progress.
            # A torn final write was never acknowledged to the operator. Keep the
            # bytes aside, then terminate the line so later appends stay parseable.
            aside = self.path.with_name(self.path.name + f".torn-{uuid.uuid4().hex[:8]}")
            descriptor = os.open(aside, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as output:
                output.write(partial)
            os.truncate(self.path, len(data) - len(partial))

    def _apply(self, action):
        for change in action["changes"]:
            table = self.labels if change["table"] == "labels" else self.drafts
            if change["after"] is None:
                table.pop(change["id"], None)
            else:
                table[change["id"]] = dict(change["after"])
        if action["action"] == "undo":
            self._undone.add(action["undoes"])
        self.actions.append(action)

    def _commit(self, name, changes, **extra):
        if self.read_only:
            raise LabelError("this label log was opened read-only")
        action = {"schema_version": 1, "action_id": uuid.uuid4().hex, "action": name,
                  "recorded_at": iso(self.clock()), "clock_basis": CLOCK_BASIS,
                  "changes": changes, **extra}
        line = (json.dumps(action, separators=(",", ":"), allow_nan=False) + "\n").encode()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            size = os.fstat(descriptor).st_size
            try:
                view = memoryview(line)
                while view:
                    view = view[os.write(descriptor, view):]
                os.fsync(descriptor)
            except OSError:
                # A fragment left here would corrupt the next successful append.
                os.ftruncate(descriptor, size)
                raise
        finally:
            os.close(descriptor)
        self._apply(action)
        return action

    @staticmethod
    def _change(table, identifier, before, after):
        return {"table": table, "id": identifier, "before": before, "after": after}

    # Queries -------------------------------------------------------------
    def open_label(self, node):
        for record in self.labels.values():
            if record["node"] == node and record["status"] == "active" and record["end_at"] is None:
                return record
        return None

    def snapshot(self):
        with self.lock:
            labels = sorted(self.labels.values(), key=lambda r: (r["start_at"], r["label_id"]))
            drafts = sorted(self.drafts.values(), key=lambda r: r["recorded_at"])
            undoable = self._undoable()
            return {"labels": [dict(r) for r in labels], "drafts": [dict(r) for r in drafts],
                    "undo": None if undoable is None else
                    {"action": undoable["action"], "action_id": undoable["action_id"],
                     "recorded_at": undoable["recorded_at"],
                     "nodes": sorted({(c["after"] or c["before"])["node"] for c in undoable["changes"]})}}

    def _overlap(self, record):
        start = parse_time(record["start_at"])
        end = parse_time(record["end_at"]) if record["end_at"] else None
        for other in self.labels.values():
            if (other["label_id"] == record["label_id"] or other["node"] != record["node"]
                    or other["status"] != "active"):
                continue
            other_start = parse_time(other["start_at"])
            other_end = parse_time(other["end_at"]) if other["end_at"] else None
            if (other_end is None or start < other_end) and (end is None or other_start < end):
                return other
        return None

    def _existing(self, label_id, revision=None):
        record = self.labels.get(label_id)
        if record is None or record["status"] != "active":
            raise LabelError("that label does not exist or was voided")
        if revision is not None and record["revision"] != revision:
            raise LabelError("the label changed since this page loaded it; reload and retry")
        return record

    def _members(self, record):
        """The active labels made by the same report, the given one included."""
        group = record.get("group_id")
        if not group:
            return [record]
        return [r for r in self.labels.values() if r.get("group_id") == group and r["status"] == "active"]

    def _closing_open(self, nodes, now):
        """End whatever is open on these nodes, taking any grouped partner with it."""
        ending = {}
        for node in nodes:
            current = self.open_label(node)
            if current:
                for member in self._members(current):
                    if member["end_at"] is None:
                        ending[member["label_id"]] = member
        return [change for member in ending.values() for change in self._closing(member, now)]

    # Operator actions ----------------------------------------------------
    def _new_label(self, node, presence, posture, confirmed, note, kind, session_id,
                   client_time, now, draft_id=None):
        return {"label_id": "lbl-" + uuid.uuid4().hex[:12], "revision": 1, "node": node,
                "presence": presence, "posture": posture, "confirmed_empty": confirmed,
                "note": note, "status": "active", "start_at": iso(now), "end_at": None,
                "provenance": {"source": "operator_report", "kind": kind, "draft_id": draft_id,
                               "identity_inference": False, "times_corrected": False},
                "clock": {"basis": CLOCK_BASIS, "client_reported_at": client_time,
                          "transition_margin_s": TRANSITION_MARGIN_SECONDS},
                "session_id_at_start": session_id, "created_at": iso(now), "updated_at": iso(now),
                "synthetic": False}

    def start(self, nodes, presence, posture=None, *, confirmed_empty=False, note="",
              session_id=None, client_time=None, synthetic=False, room=None):
        """Begin an interval now, ending any open interval on the same nodes.

        ``nodes`` is one node name or all the names one report covers; the label
        of the first is returned.
        """
        nodes = [nodes] if isinstance(nodes, str) else list(nodes)
        posture, confirmed = _claim(presence, posture, confirmed_empty)
        note = _text(note, "note")
        client_time = _text(client_time, "client_time", 40) or None
        with self.lock:
            now = self.clock()
            current = [self.open_label(node) for node in nodes]
            if (all(c and (c["presence"], c["posture"]) == (presence, posture)
                    and note in ("", c["note"]) for c in current)
                    and len({c.get("group_id") or c["label_id"] for c in current}) == 1):
                return dict(current[0])  # Repeated click: same ongoing report.
            changes = self._closing_open(nodes, now)
            group = "grp-" + uuid.uuid4().hex[:12]
            records = []
            for node in nodes:
                record = self._new_label(node, presence, posture, confirmed, note, "operator_live",
                                         session_id, client_time, now)
                record.update(synthetic=bool(synthetic), group_id=group, room=room)
                changes.append(self._change("labels", record["label_id"], None, record))
                records.append(record)
            self._commit("start", changes)
            return dict(records[0])

    def add(self, nodes, presence, posture=None, *, start_at, end_at, confirmed_empty=False,
            note="", session_id=None, client_time=None, synthetic=False, room=None):
        """Record an interval the operator reports afterwards. It never replaces another."""
        nodes = [nodes] if isinstance(nodes, str) else list(nodes)
        posture, confirmed = _claim(presence, posture, confirmed_empty)
        note = _text(note, "note")
        client_time = _text(client_time, "client_time", 40) or None
        start, end = parse_time(start_at), parse_time(end_at)
        if end <= start:
            raise LabelError("end must be after start")
        with self.lock:
            now = self.clock()
            if (end - now).total_seconds() > FUTURE_TOLERANCE_SECONDS:
                raise LabelError("label times cannot be in the future")
            group = "grp-" + uuid.uuid4().hex[:12]
            changes, records = [], []
            for node in nodes:
                record = self._new_label(node, presence, posture, confirmed, note,
                                         "operator_retrospective", session_id, client_time, now)
                record.update(start_at=iso(start), end_at=iso(end), synthetic=bool(synthetic),
                              group_id=group, room=room)
                if self._overlap(record):
                    raise LabelError(f"part of that time already has a report on {node}; "
                                     "correct or void that one first")
                changes.append(self._change("labels", record["label_id"], None, record))
                records.append(record)
            self._commit("add", changes)
            return dict(records[0])

    def _closing(self, current, now):
        if current is None:
            return []
        ended = {**current, "end_at": iso(now), "updated_at": iso(now),
                 "revision": current["revision"] + 1}
        return [self._change("labels", current["label_id"], current, ended)]

    def end(self, label_id):
        with self.lock:
            record = self._existing(label_id)
            if record["end_at"] is not None:
                raise LabelError("that label already ended; use correct to change its time")
            now = self.clock()
            self._commit("end", [change for member in self._members(record) if member["end_at"] is None
                                 for change in self._closing(member, now)])
            return dict(self.labels[label_id])

    def correct(self, label_id, revision, changes, reason):
        reason = _text(reason, "reason", required=True)
        allowed = {"presence", "posture", "confirmed_empty", "note", "start_at", "end_at"}
        if not isinstance(changes, dict) or not changes or set(changes) - allowed:
            raise LabelError("correction needs changes among " + ", ".join(sorted(allowed)))
        if type(revision) is not int:
            raise LabelError("correction needs the label revision it was based on")
        with self.lock:
            target = self._existing(label_id, revision)
            now = self.clock()
            corrected = [(before, self._corrected(before, changes, now)) for before in self._members(target)]
            self._commit("correct", [self._change("labels", before["label_id"], before, after)
                                     for before, after in corrected], reason=reason)
            return dict(self.labels[label_id])

    def _corrected(self, before, changes, now):
        after = dict(before)
        presence = changes.get("presence", before["presence"])
        same_presence = presence == before["presence"]
        posture = changes.get("posture", before["posture"] if same_presence else None)
        confirmed = changes.get("confirmed_empty",
                                before["confirmed_empty"] if same_presence else False)
        after["presence"] = presence
        after["posture"], after["confirmed_empty"] = _claim(presence, posture, confirmed)
        if "note" in changes:
            after["note"] = _text(changes["note"], "note")
        corrected_times = False
        for field in ("start_at", "end_at"):
            if field not in changes:
                continue
            if field == "end_at" and changes[field] is None:
                if before["end_at"] is not None:
                    raise LabelError("an ended label cannot be reopened; start a new one")
                continue
            moment = parse_time(changes[field])
            if (moment - now).total_seconds() > FUTURE_TOLERANCE_SECONDS:
                raise LabelError("label times cannot be in the future")
            if before[field] is None or abs((moment - parse_time(before[field])).total_seconds()) >= 0.001:
                after[field] = iso(moment)
                corrected_times = True
        if after["end_at"] and parse_time(after["end_at"]) <= parse_time(after["start_at"]):
            raise LabelError("end must be after start")
        other = self._overlap(after)
        if other:
            raise LabelError(f"that interval overlaps label {other['label_id']} on {after['node']}")
        if corrected_times:
            after["provenance"] = {**after["provenance"], "times_corrected": True}
        after.update(revision=before["revision"] + 1, updated_at=iso(now))
        return after

    def void(self, label_id, reason):
        reason = _text(reason, "reason", required=True)
        with self.lock:
            target = self._existing(label_id)
            now = iso(self.clock())
            self._commit("void", [self._change("labels", before["label_id"], before,
                                               {**before, "status": "void", "updated_at": now,
                                                "revision": before["revision"] + 1})
                                  for before in self._members(target)], reason=reason)
            return dict(self.labels[label_id])

    def _undoable(self):
        for action in reversed(self.actions):
            if action["action"] not in ("undo", "import_draft") and action["action_id"] not in self._undone:
                return action
        return None

    def undo(self, action_id):
        """Reverse the latest action still in effect, only if it is the one the caller saw."""
        with self.lock:
            target = self._undoable()
            if target is None:
                raise LabelError("nothing to undo")
            if action_id != target["action_id"]:
                raise LabelError("the latest change is no longer the one shown; check the table and retry")
            moment = self.clock()
            reopens = any(change["table"] == "labels" and change["before"] is not None
                          and change["before"]["status"] == "active" and change["before"]["end_at"] is None
                          for change in target["changes"])
            if reopens and (moment - parse_time(target["recorded_at"])).total_seconds() > REOPEN_WINDOW_SECONDS:
                raise LabelError("undoing this now would mark a report as true for all the time since; "
                                 "use Correct or Void, or start a new report")
            now = iso(moment)
            changes = []
            for change in reversed(target["changes"]):
                table = self.labels if change["table"] == "labels" else self.drafts
                current = table.get(change["id"])
                restored = change["before"]
                if change["table"] == "labels":
                    if restored is None:
                        # A created label stays visible in history as void.
                        restored = {**current, "status": "void"}
                    restored = {**restored, "revision": current["revision"] + 1, "updated_at": now}
                changes.append(self._change(change["table"], change["id"], current, restored))
            self._commit("undo", changes, undoes=target["action_id"])
            return {"undone": target["action"], "recorded_at": target["recorded_at"]}

    # Prior statements ----------------------------------------------------
    def import_draft(self, path: Path):
        """Record a prior user statement as a draft. It is never an interval."""
        data = Path(path).read_bytes()
        try:
            value = json.loads(data)
            statement = _text(value["statement"], "statement", 1000, required=True)
            node = _text(value["node"], "node", 64, required=True)
            presence = value["presence"]
            posture = value.get("posture")
            recorded_at = iso(parse_time(value["recorded_at"]))
        except (KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
            raise LabelError(f"not an operator statement file: {path}") from None
        if presence not in PRESENCE:
            raise LabelError(f"unsupported presence in {path}")
        if presence == "person_present" and posture not in (None, *POSTURES):
            raise LabelError(f"unsupported posture in {path}")
        identifier = "drf-" + hashlib.sha256(data).hexdigest()[:12]
        with self.lock:
            if identifier in self.drafts:
                return dict(self.drafts[identifier])
            record = {"draft_id": identifier, "node": node, "presence": presence, "posture": posture,
                      "statement": statement, "recorded_at": recorded_at, "observed_at": None,
                      "relation": value.get("spatial_relation"), "status": "pending",
                      "source_sha256": hashlib.sha256(data).hexdigest()}
            self._commit("import_draft", [self._change("drafts", identifier, None, record)])
            return dict(record)

    def confirm_draft(self, draft_id, *, still_true, session_id=None, client_time=None, synthetic=False,
                      nodes=None, room=None):
        """The operator says the statement holds now; the interval starts now."""
        if still_true is not True:
            raise LabelError("confirm that the statement is still true right now")
        client_time = _text(client_time, "client_time", 40) or None
        with self.lock:
            draft = self.drafts.get(draft_id)
            if draft is None or draft["status"] != "pending":
                raise LabelError("that draft is not pending")
            if draft["presence"] == "empty":
                raise LabelError("an imported statement cannot confirm an empty room; use the empty button")
            posture, confirmed = _claim(draft["presence"], draft["posture"], False)
            now = self.clock()
            nodes = list(nodes or [draft["node"]])
            changes = self._closing_open(nodes, now)
            group = "grp-" + uuid.uuid4().hex[:12]
            records = []
            for node in nodes:
                near = "closest to this node (user-reported)" if draft.get("relation") else ""
                record = self._new_label(node, draft["presence"], posture, confirmed,
                                         near if node == draft["node"] else "",
                                         "operator_confirmed_statement", session_id, client_time, now, draft_id)
                record.update(synthetic=bool(synthetic), group_id=group, room=room)
                changes.append(self._change("labels", record["label_id"], None, record))
                records.append(record)
            changes.append(self._change("drafts", draft_id, draft, {**draft, "status": "confirmed"}))
            self._commit("confirm_draft", changes)
            return dict(next(r for r in records if r["node"] == draft["node"]))

    def dismiss_draft(self, draft_id):
        with self.lock:
            draft = self.drafts.get(draft_id)
            if draft is None or draft["status"] != "pending":
                raise LabelError("that draft is not pending")
            self._commit("dismiss_draft", [self._change("drafts", draft_id, draft,
                                                        {**draft, "status": "dismissed"})])
