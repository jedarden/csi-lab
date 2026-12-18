"""Local web console: live CSI channel traces and operator labelling.

    python3 -m csi_lab.console serve --tailnet
    python3 -m csi_lab.console serve --demo          # synthetic, no hardware
    python3 -m csi_lab.console export --session rec-...

It listens on loopback, plus the tailnet address only when asked. Tailnet
callers must be signed in as an allowed user; local processes are trusted.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit
import uuid

from . import __version__, activity
from .capture_control import Controller, NodeConfig, REPOSITORY, load_nodes
from .export import export_session
from .labels import LabelError, LabelStore, TRANSITION_MARGIN_SECONDS
from .live import BUCKET_SECONDS, PROFILE_CEILING, WINDOW_POLICY
from .storage import default_data_root


WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/app.css": ("app.css", "text/css"), "/agentation.js": ("agentation.js", "text/javascript"),
          "/activity.js": ("activity.js", "text/javascript")}
BODY_LIMIT = 16384
POST_HEADER = "X-CSI-Console"


class Console:
    """Request-independent application state."""

    def __init__(self, controller: Controller, store: LabelStore):
        self.controller, self.store = controller, store
        self.boot_id = uuid.uuid4().hex
        self.replays: dict[str, dict] = {}  # session -> {"status": ..., "error": ...}
        self.replay_lock = threading.Lock()

    def activity(self, session):
        """A finished session's per-board activity, computed in the background the first time."""
        controller = self.controller
        if session not in controller.sessions():
            raise ValueError("no such recording session")
        if session == controller.session_id() and any(n.running for n in controller.nodes.values()):
            raise ValueError("this session is still recording; the live view shows it")
        cache = controller.root / "activity" / f"{session}.json"
        with self.replay_lock:
            job = self.replays.get(session)
            if cache.exists():
                return {"status": "ready", **activity.cached(controller.root, session)}
            if job and job["status"] == "failed":
                del self.replays[session]  # Reported once; the next request tries again.
                return dict(job)
            if job is None:
                job = self.replays[session] = {"status": "computing", "error": None}
                threading.Thread(target=self._compute, args=(session, job), daemon=True).start()
            return dict(job)

    def _compute(self, session, job):
        try:
            activity.cached(self.controller.root, session)
        except (OSError, ValueError, KeyError) as error:
            job.update(status="failed", error=str(error))
        else:
            job["status"] = "ready"

    def state(self, since=0):
        now = time.time()
        controller = self.controller
        # Taken before the nodes are read one by one: a point numbered after
        # this is left for the next request instead of being skipped.
        cursor = next(controller.sequence)
        return {"version": __version__, "boot_id": self.boot_id, "server_time": now, "cursor": cursor,
                "session_id": controller.session_id(), "sessions": controller.sessions()[:20],
                "free_gb": round(controller.free_gb(), 1), "max_minutes": controller.max_minutes,
                "bucket_seconds": BUCKET_SECONDS, "window_policy": WINDOW_POLICY,
                "profile_ceiling": PROFILE_CEILING, "margin_seconds": TRANSITION_MARGIN_SECONDS,
                "nodes": [node.snapshot(now, since, cursor) for node in controller.nodes.values()],
                **self.store.snapshot()}

    def _label_node(self, identifier):
        node = self.controller.node(identifier)
        if node.config.transport == "replay":
            raise LabelError("a replay shows recorded data; live labels would not describe it")
        return node

    def _room(self, identifier):
        """The room of this node and every live board in it: one report covers them all."""
        node = self._label_node(identifier)
        room = node.config.room
        members = [n for n in self.controller.nodes.values()
                   if room and n.config.room == room and n.config.transport != "replay"]
        return room or node.config.id, members or [node]

    def _report(self, identifier):
        room, members = self._room(identifier)
        return [n.config.id for n in members], {
            "room": room, "synthetic": any(n.synthetic for n in members),
            "session_id": self.controller.session_id() if any(n.running for n in members) else None}

    def post(self, path, body):
        if path == "/api/capture/start":
            self.controller.start(body.get("node"), body.get("minutes"))
        elif path == "/api/capture/start-all":
            self.controller.start_all(body.get("minutes"))
        elif path == "/api/capture/stop-all":
            self.controller.stop_all()
        elif path == "/api/capture/stop":
            self.controller.stop(body.get("node"))
        elif path == "/api/labels/start":
            nodes, report = self._report(body.get("node"))
            return self.store.start(
                nodes, body.get("presence"), body.get("posture"),
                confirmed_empty=body.get("confirmed_empty", False), note=body.get("note", ""),
                client_time=body.get("client_time"), **report)
        elif path == "/api/labels/add":
            nodes, report = self._report(body.get("node"))
            return self.store.add(
                nodes, body.get("presence"), body.get("posture"),
                start_at=body.get("start_at"), end_at=body.get("end_at"),
                confirmed_empty=body.get("confirmed_empty", False), note=body.get("note", ""),
                client_time=body.get("client_time"), **report)
        elif path == "/api/labels/end":
            return self.store.end(body.get("label_id"))
        elif path == "/api/labels/correct":
            return self.store.correct(body.get("label_id"), body.get("revision"),
                                      body.get("changes"), body.get("reason"))
        elif path == "/api/labels/void":
            return self.store.void(body.get("label_id"), body.get("reason"))
        elif path == "/api/labels/undo":
            return self.store.undo(body.get("action_id"))
        elif path == "/api/drafts/confirm":
            draft = self.store.drafts.get(body.get("draft_id"))
            if draft is None:
                raise LabelError("that draft is not pending")
            nodes, report = self._report(draft["node"])
            return self.store.confirm_draft(
                draft["draft_id"], still_true=body.get("still_true"), nodes=nodes,
                client_time=body.get("client_time"), **report)
        elif path == "/api/drafts/dismiss":
            self.store.dismiss_draft(body.get("draft_id"))
        elif path == "/api/export":
            result = export_session(
                self.controller.root, body.get("session_id") or self.controller.session_id() or "",
                margin_seconds=body.get("margin_seconds", TRANSITION_MARGIN_SECONDS), store=self.store)
            return {key: result[key] for key in ("export_id", "path", "slices", "excluded")}
        else:
            raise KeyError(path)
        return {}


def content_security_policy():
    """Scripts come from this server or the pinned Agentation CDN; data stays here."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    inline = re.search(r'<script type="importmap">(.*?)</script>', page, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
    return ("default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
            f"script-src 'self' https://esm.sh 'sha256-{digest}'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "csi-lab-console"

    def log_message(self, *_):
        pass  # Polling would drown the journal; failures are reported to the client.

    def send(self, status, data: bytes, kind, extra=()):
        self.send_response(status)
        for key, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))),
                           ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                           ("Referrer-Policy", "no-referrer"),
                           ("Content-Security-Policy", self.server.policy), *extra):
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def json(self, value, status=HTTPStatus.OK, extra=()):
        self.send(status, json.dumps(value, allow_nan=False).encode(), "application/json", extra)

    def peer_allowed(self):
        address = self.client_address[0]
        return address.startswith("127.") or self.server.peers.allowed(address)

    def host_allowed(self):
        # A page on another site must not reach this server under its own name.
        return (self.headers.get("Host") or "").lower() in self.server.allowed_hosts

    def do_GET(self):
        if not self.peer_allowed():
            return self.json({"error": "this device is not signed in as an allowed tailnet user"},
                             HTTPStatus.FORBIDDEN)
        if not self.host_allowed():
            return self.json({"error": "unrecognized host name"}, HTTPStatus.FORBIDDEN)
        url = urlsplit(self.path)
        app = self.server.app
        try:
            if url.path in ASSETS:
                name, kind = ASSETS[url.path]
                return self.send(HTTPStatus.OK, self.server.assets[name], kind)
            if url.path == "/api/state":
                since = int(parse_qs(url.query).get("since", ["0"])[0])
                return self.json(app.state(since))
            if url.path == "/api/activity":
                return self.json(app.activity(parse_qs(url.query).get("session", [""])[0]))
            if url.path == "/api/labels.json":
                value = {**app.store.snapshot(), "audit": app.store.actions}
                return self.json(value, extra=[("Content-Disposition",
                                                'attachment; filename="csi-labels.json"')])
            self.json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except ValueError as error:
            self.json({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    do_HEAD = do_GET

    def do_POST(self):
        self.close_connection = True  # Never reuse a connection with an unread body.
        origin = self.headers.get("Origin")
        if (not self.peer_allowed() or not self.host_allowed() or self.headers.get(POST_HEADER) != "1"
                or (origin and urlsplit(origin).netloc.lower() != self.headers["Host"].lower())):
            return self.json({"error": "refused: not a same-origin console request"}, HTTPStatus.FORBIDDEN)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= BODY_LIMIT:
                raise ValueError("request body is too large")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("request body must be a JSON object")
            result = self.server.app.post(urlsplit(self.path).path, body)
            self.json({"ok": True, "result": result})
        except KeyError:
            self.json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except (ValueError, TypeError) as error:
            self.json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except OSError as error:
            self.json({"error": f"server could not complete that: {error}"},
                      HTTPStatus.INTERNAL_SERVER_ERROR)


def whois(address):
    """The tailnet's own authenticated identity for a connecting address."""
    output = subprocess.run(["tailscale", "whois", "--json", address], capture_output=True,
                            check=True, timeout=10).stdout
    return json.loads(output)


class TailnetUsers:
    """Allow only devices a listed person is signed in on; tagged machines never."""

    def __init__(self, logins=(), lookup=whois, lifetime=60.0):
        self.logins, self.lookup, self.lifetime = set(logins), lookup, lifetime
        self.cache: dict[str, tuple] = {}

    def allowed(self, address):
        if not self.logins:
            return False
        expires, answer = self.cache.get(address, (0, False))
        if time.monotonic() < expires:
            return answer
        try:
            identity = self.lookup(address)
            answer = (not identity["Node"].get("Tags")
                      and identity["UserProfile"]["LoginName"] in self.logins)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            return False  # Fail closed, and ask again next time.
        self.cache[address] = (time.monotonic() + self.lifetime, answer)
        return answer


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app, allowed_names, peers=None):
        super().__init__(address, Handler)
        self.app = app
        # Read once: an updated checkout must not put a new page on an old server.
        self.assets = {name: (WEB / name).read_bytes() for name, _ in ASSETS.values()}
        self.peers = peers or TailnetUsers()
        self.policy = content_security_policy()
        port = self.server_address[1]
        self.allowed_hosts = {f"{name.lower()}:{port}" for name in
                              {"localhost", "127.0.0.1", address[0], *allowed_names}}


def tailnet_identity():
    output = subprocess.run(["tailscale", "status", "--json"], capture_output=True, check=True,
                            timeout=10).stdout
    own = json.loads(output)["Self"]
    address = next(a for a in own["TailscaleIPs"] if ":" not in a)
    full = own["DNSName"].rstrip(".")
    return address, {address, full, full.split(".")[0]}


def demo_nodes():
    return [NodeConfig("demo-a", "synthetic", room="SYNTHETIC demo (no hardware)", rate=20),
            NodeConfig("demo-b", "synthetic", room="SYNTHETIC demo (no hardware)", rate=8)]


def serve(args) -> int:
    root = args.data.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    nodes, users = [], set(args.allow_user)
    config = args.config or root / "nodes.json"
    if config.exists():
        users |= set(json.loads(config.read_text(encoding="utf-8")).get("tailnet_users", []))
    if args.tailnet and not users:
        raise ValueError("--tailnet needs the people allowed in: add \"tailnet_users\": [\"you@example.com\"] "
                         f"to {config} or pass --allow-user (see `tailscale status`)")
    if args.demo:
        nodes = demo_nodes()
    elif args.config or (root / "nodes.json").exists() or not args.replay:
        if not config.exists():
            raise ValueError(f"no node configuration at {config}. Copy examples/console-nodes.example.json "
                             "there, or try --demo (synthetic) or --replay ID=CAPTURE_DIR.")
        nodes = load_nodes(config)
    for item in args.replay:
        identifier, _, path = item.partition("=")
        nodes.append(NodeConfig(identifier, "replay", path=path, speed=args.replay_speed,
                                room="REPLAY of a stored capture"))

    descriptor = os.open(root / "console.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError(f"another console already owns {root}") from None

    controller = Controller(root, nodes, segment_seconds=args.segment_seconds,
                            max_minutes=args.minutes, min_free_gb=args.min_free_gb)
    store = LabelStore(root / "labels.jsonl")
    for path in args.intake:
        record = store.import_draft(path)
        print(f"statement draft {record['draft_id']}: {record['status']}")
    app = Console(controller, store)

    listen, names = ["127.0.0.1"], set(args.allow_host) | {socket.gethostname()}
    if args.tailnet:
        address, tailnet_names = tailnet_identity()
        listen.append(address)
        names |= tailnet_names
    peers = TailnetUsers(users)
    servers = [Server((host, args.port), app, names, peers) for host in listen]
    # A second signal can interrupt the handler for the first, so it must take no lock:
    # Event.set() here deadlocked when two arrived together.
    received = []
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, lambda number, _frame: received.append(number))
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    port = servers[0].server_address[1]
    print(f"CSI Lab console: http://127.0.0.1:{port}/")
    if args.tailnet:
        name = max(tailnet_names, key=len)
        print(f"  from your tailnet devices: http://{name}:{port}/  (or http://{listen[1]}:{port}/)")
    sys.stdout.flush()
    try:
        for identifier in args.autostart:
            controller.start(identifier)
        while not received:
            time.sleep(0.2)
    finally:
        controller.shutdown()
        for server in servers:
            server.shutdown()
            server.server_close()
        os.close(descriptor)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("serve", help="run the web console")
    run.add_argument("--data", type=Path, default=default_data_root(REPOSITORY),
                     help="private data root (default: the relocated root once moved there, "
                          "else data/console, ignored by git)")
    run.add_argument("--config", type=Path, help="node configuration (default: DATA/nodes.json)")
    run.add_argument("--port", type=int, default=8790)
    run.add_argument("--tailnet", action="store_true", help="also listen on this host's tailnet address")
    run.add_argument("--allow-user", action="append", default=[],
                     help="tailnet login allowed to connect with --tailnet (also nodes.json tailnet_users)")
    run.add_argument("--allow-host", action="append", default=[], help="extra accepted Host name")
    run.add_argument("--demo", action="store_true", help="two SYNTHETIC nodes; no hardware is touched")
    run.add_argument("--replay", action="append", default=[], metavar="ID=CAPTURE_DIR")
    run.add_argument("--replay-speed", type=float, default=1.0)
    run.add_argument("--intake", action="append", default=[], type=Path,
                     help="operator statement JSON to import as an unconfirmed draft")
    run.add_argument("--autostart", action="append", default=[], metavar="NODE_ID")
    run.add_argument("--minutes", type=float, default=60.0, help="capture time limit per Start")
    run.add_argument("--segment-seconds", type=float, default=300.0)
    run.add_argument("--min-free-gb", type=float, default=5.0)
    out = commands.add_parser("export", help="export one recording session's labelled intervals")
    out.add_argument("--data", type=Path, default=default_data_root(REPOSITORY))
    out.add_argument("--session", required=True)
    out.add_argument("--margin-seconds", type=float, default=TRANSITION_MARGIN_SECONDS)
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            return serve(args)
        result = export_session(args.data, args.session, margin_seconds=args.margin_seconds)
        print(json.dumps({k: result[k] for k in ("export_id", "path", "slices", "excluded")}, indent=2))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"csi-lab console: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
