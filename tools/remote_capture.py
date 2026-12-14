#!/usr/bin/env python3
"""Capture real CSI over trusted SSH without installing remote dependencies."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
import errno
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import select
import shlex
import signal
import stat
import struct
import subprocess
import sys
import termios
import time
import tty


EVENT_PREFIX = "CSI_REMOTE_EVENT "
BAUDS = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
DRAIN_SECONDS = 2.0
CONSUMER_EOF_GRACE_SECONDS = 2.0
# stdin remains the exact source file until the final root Python interpreter.
LAUNCHER = (
    "import os,sys; a=[sys.executable,'-','--_remote',sys.argv[1]]; "
    "a=a if os.geteuid()==0 else ['sudo','-n']+a; os.execvp(a[0],a)"
)


@dataclass(frozen=True)
class Config:
    ssh: str
    output: Path
    node: str
    session: str
    duration: float = 30.0
    baud: int = 115200
    label: str = "unlabeled"
    device: str | None = None
    jump: str | None = None
    known_hosts: Path | None = None
    timeout: float | None = None
    user: str | None = None
    remote_python: str = "python3"
    reset: str = "none"


def positive_seconds(value):
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise argparse.ArgumentTypeError("must be finite and positive")
    return result


def validate_alias(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value):
        raise ValueError("SSH host/jump must be a hostname or configured alias")
    return value


def validate_device(value):
    if value is not None:
        path = PurePosixPath(value)
        if (path.parent != PurePosixPath("/dev/serial/by-id") or
                path.name in ("", ".", "..") or any(c in value for c in "\x00\r\n")):
            raise ValueError("device must be an exact /dev/serial/by-id/ entry")
    return value


def validate_remote_python(value):
    if re.fullmatch(r"python3(?:\.[0-9]+)?", value):
        return value
    path = PurePosixPath(value)
    if (not path.is_absolute() or path.name in ("", ".", "..") or ".." in path.parts or
            any(c in value for c in "\x00\r\n")):
        raise ValueError("remote-python must be a Python 3 command or exact absolute interpreter path")
    return value


def ssh_options(known_hosts=None):
    options = ["-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
               "-o", "PermitLocalCommand=no", "-o", "ConnectTimeout=10",
               "-o", "ConnectionAttempts=1", "-o", "ServerAliveInterval=5",
               "-o", "ServerAliveCountMax=2", "-o", "ControlMaster=no",
               "-o", "ControlPath=none", "-o", "ControlPersist=no"]
    if known_hosts is not None:
        path = str(Path(known_hosts).expanduser().resolve(strict=True))
        if not Path(path).is_file() or any(c in path for c in "\x00\r\n"):
            raise ValueError("known-hosts must be an existing regular file")
        # OpenSSH's -o parser has its own quoting, separate from the shell.
        escaped = path.replace("\\", "\\\\").replace('"', '\\"')
        options += ["-o", 'UserKnownHostsFile="' + escaped + '"']
    return options


def ssh_command(config):
    validate_alias(config.ssh)
    validate_device(config.device)
    if config.reset not in ("none", "esp32-rts"):
        raise ValueError("unsupported reset mode")
    command = ["ssh", *ssh_options(config.known_hosts)]
    if config.user is not None:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", config.user):
            raise ValueError("SSH user must be a simple account name")
        command += ["-l", config.user]
    if config.jump:
        validate_alias(config.jump)
        # The jump uses its existing host trust; --known-hosts applies to target.
        proxy = shlex.join(["ssh", *ssh_options(), "-W", "%h:%p", config.jump])
        command += ["-o", "ProxyCommand=" + proxy]
    remote = {"device": config.device, "duration": config.duration, "baud": config.baud,
              "reset": config.reset}
    command += [config.ssh, shlex.join([validate_remote_python(config.remote_python), "-c", LAUNCHER,
                                      json.dumps(remote, separators=(",", ":"))])]
    return command


def select_device(exact=None):
    """Use a stable by-id entry, never guess a tty number or pick first of many."""
    validate_device(exact)
    candidates = [Path(exact)] if exact else sorted(Path("/dev/serial/by-id").glob("*"))
    if len(candidates) != 1:
        raise RuntimeError("serial_device_not_unique")
    path = candidates[0]
    if not path.is_symlink():
        raise RuntimeError("serial_by_id_entry_not_a_symlink")
    resolved = path.resolve(strict=True)
    if not re.fullmatch(r"/dev/tty(?:USB|ACM)[0-9]+", str(resolved)):
        raise RuntimeError("unsupported_serial_device")
    info = path.stat()
    if not stat.S_ISCHR(info.st_mode):
        raise RuntimeError("serial_device_not_character_device")
    return path, resolved, info.st_rdev


def scan_owners(rdev, exclude=None):
    """Fail closed on every inaccessible process/FD; ignore only vanished entries."""
    if os.geteuid() != 0:
        raise RuntimeError("root_ownership_scan_required")
    holders = []
    unreadable = 0
    processes = 0
    for folder in Path("/proc").glob("[0-9]*/fd"):
        try:
            descriptors = list(folder.iterdir())
            processes += 1
        except FileNotFoundError:
            continue
        except PermissionError:
            unreadable += 1
            continue
        for descriptor in descriptors:
            if exclude == (int(folder.parent.name), descriptor.name):
                continue
            try:
                info = descriptor.stat()
            except FileNotFoundError:
                continue
            except PermissionError:
                unreadable += 1
                continue
            if stat.S_ISCHR(info.st_mode) and info.st_rdev == rdev:
                holders.append({"pid": int(folder.parent.name), "fd": descriptor.name})
    if not processes:
        raise RuntimeError("root_ownership_scan_unavailable")
    return {"holders": holders, "unreadable": unreadable, "processes": processes}


def require_clear(scan):
    if scan["holders"] or scan["unreadable"]:
        raise RuntimeError("serial_ownership_not_clear")


def remote_event(event, **fields):
    print(EVENT_PREFIX + json.dumps({"schema_version": 1, "event": event, **fields}),
          file=sys.stderr, flush=True)


def write_before_deadline(fd, data, deadline, progress=None):
    """A blocked SSH receiver must not leave the remote TTY open indefinitely."""
    sent = 0
    while sent < len(data):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("output_backpressure_timeout")
        _, writable, _ = select.select([], [fd], [], min(1.0, remaining))
        if writable:
            if time.monotonic() >= deadline:
                raise TimeoutError("output_backpressure_timeout")
            try:
                count = os.write(fd, memoryview(data)[sent:])
                if count <= 0:
                    raise BrokenPipeError("output_closed")
                sent += count
                if progress:
                    progress(count)
            except BlockingIOError:
                continue
    return sent


def output_closed(fd):
    """True once the receiving end of our output pipe or socket has gone away.

    A silent board produces no write that could fail, so without this the port
    stays held until the read window ends after the controller disconnects.
    """
    try:
        poller = select.poll()
        poller.register(fd, 0)  # Errors and hangups are always reported.
        return any(event & (select.POLLERR | select.POLLHUP) for _, event in poller.poll(0))
    except (OSError, ValueError, AttributeError):
        return False


def uart_8n1_no_flow(attrs, baud):
    """Set the complete physical UART format, independent of inherited flags."""
    attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB |
                  getattr(termios, "PARODD", 0) | getattr(termios, "CRTSCTS", 0))
    attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
    attrs[4] = attrs[5] = getattr(termios, "B" + str(baud))
    return attrs


def reset_esp32_rts(fd):
    """Explicit classic ESP32 auto-reset circuit operation; never the default."""
    fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("I", termios.TIOCM_DTR))
    try:
        fcntl.ioctl(fd, termios.TIOCMBIS, struct.pack("I", termios.TIOCM_RTS))
        time.sleep(0.1)
    finally:
        # Release EN even if the reset pulse is interrupted. Do not flush input.
        fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("I", termios.TIOCM_RTS))


def remote_main(config):
    fd = None
    original = None
    restored = False
    read_bytes = sent_bytes = 0
    started = None
    exit_code = 2
    error = None
    reset_applied = False

    def interrupted(signum, _frame):
        raise InterruptedError("capture_signal_" + str(signum))

    def wrote(count):
        nonlocal sent_bytes
        sent_bytes += count

    try:
        duration = positive_seconds(config["duration"])
        baud = int(config["baud"])
        reset = config.get("reset", "none")
        if reset not in ("none", "esp32-rts"):
            raise ValueError("unsupported_reset_mode")
        if baud not in BAUDS or not hasattr(termios, "B" + str(baud)):
            raise ValueError("unsupported_baud")
        for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGALRM):
            signal.signal(signum, interrupted)
        signal.setitimer(signal.ITIMER_REAL, duration + 30 + DRAIN_SECONDS)
        by_id, resolved, rdev = select_device(config.get("device"))
        before = scan_owners(rdev)
        remote_event("ownership", by_id=str(by_id), device=str(resolved), **before)
        require_clear(before)
        access = os.O_RDWR if reset == "esp32-rts" else os.O_RDONLY
        fd = os.open(by_id, access | os.O_NOCTTY | os.O_NONBLOCK)
        opened = os.fstat(fd)
        if not stat.S_ISCHR(opened.st_mode) or opened.st_rdev != rdev:
            raise RuntimeError("serial_device_changed_during_open")
        fcntl.ioctl(fd, termios.TIOCEXCL)
        require_clear(scan_owners(rdev, (os.getpid(), str(fd))))
        original = termios.tcgetattr(fd)
        tty.setraw(fd, termios.TCSANOW)
        attrs = termios.tcgetattr(fd)
        attrs = uart_8n1_no_flow(attrs, baud)
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        if reset == "esp32-rts":
            reset_esp32_rts(fd)
            reset_applied = True
            remote_event("reset", mode=reset, pulse_seconds=0.1,
                         dtr="deasserted", rts="released")
        output_fd = sys.stdout.fileno()
        os.set_blocking(output_fd, False)
        started = time.monotonic()
        read_deadline = started + duration
        drain_deadline = read_deadline + DRAIN_SECONDS
        while time.monotonic() < read_deadline:
            remaining = read_deadline - time.monotonic()
            if remaining <= 0:
                break
            readable, _, _ = select.select([fd], [], [], min(1.0, remaining))
            if output_closed(output_fd):
                raise BrokenPipeError("output_closed")
            if not readable:
                continue
            # select may wake late. Never initiate another read after the window.
            if time.monotonic() >= read_deadline:
                break
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if not data:
                raise OSError(errno.ENODEV, "serial_device_disconnected")
            read_bytes += len(data)
            # Finish only this already-read chunk; the drain allowance is global,
            # never renewed per write/chunk and never extends the read window.
            write_before_deadline(output_fd, data, drain_deadline, wrote)
        exit_code = 0
    except Exception as exc:
        error = type(exc).__name__ + ": " + str(exc)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        if fd is not None:
            try:
                if original is not None:
                    termios.tcsetattr(fd, termios.TCSANOW, original)
                    restored = True
            except OSError as exc:
                error = "termios_restore_failed: " + str(exc)
                exit_code = 2
            finally:
                try:
                    os.close(fd)
                except OSError as exc:
                    error = "serial_close_failed: " + str(exc)
                    exit_code = 2
        remote_event("complete", exit_code=exit_code, error=error,
                     tty_opened=fd is not None, termios_restored=restored,
                     read_window_seconds=config.get("duration"),
                     drain_allowance_seconds=DRAIN_SECONDS,
                     reset_mode=config.get("reset", "none"), reset_applied=reset_applied,
                     read_bytes=read_bytes, sent_bytes=sent_bytes, baud=config.get("baud"),
                     elapsed_seconds=round(time.monotonic() - started, 6) if started is not None else None)
    return exit_code


def private_file(path, binary=False):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(descriptor, "wb" if binary else "w")


def write_json(path, value):
    with private_file(path) as output:
        json.dump(value, output, indent=2)
        output.write("\n")


def stop_process(process, signum=signal.SIGTERM, grace_seconds=3.0):
    if process is not None and process.poll() is None:
        try:
            os.killpg(process.pid, signum)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=grace_seconds)
            except subprocess.TimeoutExpired:
                return False
    return process is None or process.poll() is not None


def finish_consumer(process):
    """After producer closure, let readline consume EOF before any interrupt.

    Two seconds for EOF, then two each for INT/KILL retain the existing maximum
    six-second consumer cleanup budget rather than adding an unbounded drain.
    """
    if process is None or process.poll() is not None:
        return True
    try:
        process.wait(timeout=CONSUMER_EOF_GRACE_SECONDS)
        return True
    except subprocess.TimeoutExpired:
        return stop_process(process, signal.SIGINT, grace_seconds=2.0)


def producer_events(path):
    events = []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith(EVENT_PREFIX):
            try:
                event = json.loads(line[len(EVENT_PREFIX):])
                if isinstance(event, dict):
                    events.append(event)
            except ValueError:
                continue
    return events


def run_capture(config):
    command = ssh_command(config)  # Validate parameters before reserving/output/SSH.
    duration = positive_seconds(config.duration)
    timeout = positive_seconds(config.timeout if config.timeout is not None else duration + 45)
    if config.baud not in BAUDS:
        raise ValueError("unsupported baud")
    if not config.node.strip() or not config.session.strip():
        raise ValueError("node and session must be nonempty")
    output = Path(config.output).resolve()
    # Refuse even a symlink to an empty directory; do not resolve it before mkdir.
    Path(config.output).mkdir(mode=0o700, parents=True, exist_ok=False)
    capture = output / "capture"
    repo = Path(__file__).resolve().parents[1]
    consumer_command = [sys.executable, "-m", "csi_lab", "capture", "--input", "-",
                        "--output", str(capture), "--node=" + config.node,
                        "--session=" + config.session, "--label=" + config.label]
    source_bytes = Path(__file__).read_bytes()
    with private_file(output / "producer-source.py", True) as source_file:
        source_file.write(source_bytes)
    transport = {"schema_version": 1, "kind": "real_remote_capture", "synthetic": False,
                 "started_at": datetime.now(timezone.utc).isoformat(),
                 "producer_source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                 "ssh": config.ssh, "user": config.user, "jump": config.jump, "baud": config.baud,
                 "remote_python": config.remote_python,
                 "duration_seconds": duration, "timeout_seconds": timeout,
                 "reset_mode": config.reset,
                 "drain_allowance_seconds": DRAIN_SECONDS,
                 "consumer_eof_grace_seconds": CONSUMER_EOF_GRACE_SECONDS,
                 "device": config.device, "label": config.label, "node": config.node,
                 "session": config.session, "ssh_command": command,
                 "consumer_command": consumer_command, "status": "starting"}
    write_json(output / "request.json", transport)
    producer = consumer = None
    timed_out = interrupted = False
    failure = None
    summary_exit = None
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        producer_stderr = stack.enter_context(private_file(output / "producer.stderr", True))
        consumer_log = stack.enter_context(private_file(output / "capture-cli.log", True))
        source = stack.enter_context((output / "producer-source.py").open("rb"))
        try:
            consumer = subprocess.Popen(consumer_command, stdin=subprocess.PIPE,
                                        stdout=consumer_log, stderr=subprocess.STDOUT,
                                        cwd=repo, start_new_session=True, umask=0o077)
            try:
                producer = subprocess.Popen(command, stdin=source, stdout=consumer.stdin,
                                            stderr=producer_stderr, start_new_session=True,
                                            umask=0o077)
            finally:
                consumer.stdin.close()
            producer.wait(timeout=max(0.001, deadline - time.monotonic()))
            consumer.wait(timeout=max(0.001, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
            failure = "local_capture_timeout"
        except KeyboardInterrupt:
            interrupted = True
            failure = "operator_interrupt"
        except Exception as exc:
            failure = type(exc).__name__ + ": " + str(exc)
        finally:
            producer_stopped = stop_process(producer)
            consumer_stopped = finish_consumer(consumer)
            if not producer_stopped or not consumer_stopped:
                failure = failure or "child_termination_unconfirmed"
    if (capture / "metadata.json").exists() and time.monotonic() < deadline and not interrupted:
        with private_file(output / "quality.json", True) as quality, private_file(
                output / "summary.stderr", True) as error:
            try:
                summary_exit = subprocess.run(
                    [sys.executable, "-m", "csi_lab", "summarize", str(capture)],
                    cwd=repo, stdout=quality, stderr=error, umask=0o077,
                    timeout=min(30, max(0.001, deadline - time.monotonic()))).returncode
            except subprocess.TimeoutExpired:
                failure = failure or "summary_timeout"
            except OSError as exc:
                failure = failure or "summary_setup_failed: " + str(exc)
    events = producer_events(output / "producer.stderr")
    completion = next((e for e in reversed(events) if e.get("event") == "complete"), None)
    raw_bytes = (capture / "raw.log").stat().st_size if (capture / "raw.log").exists() else None
    evidence_ok = bool(completion and completion.get("exit_code") == 0 and
                       completion.get("termios_restored") is True and
                       completion.get("sent_bytes") == completion.get("read_bytes") == raw_bytes)
    producer_exit = producer.returncode if producer else None
    consumer_exit = consumer.returncode if consumer else None
    success = (not failure and producer_exit == consumer_exit == summary_exit == 0 and evidence_ok)
    transport.update(status="completed" if success else "interrupted" if interrupted else "failed",
                     ended_at=datetime.now(timezone.utc).isoformat(),
                     producer_exit=producer_exit, consumer_exit=consumer_exit,
                     summary_exit=summary_exit, timed_out=timed_out, error=failure,
                     producer_events=events, raw_bytes=raw_bytes,
                     restoration_and_byte_count_verified=evidence_ok)
    if not success and not failure:
        transport["error"] = "child_failure_or_missing_producer_evidence"
    write_json(output / "transport.json", transport)
    print(json.dumps({key: transport[key] for key in ["status", "producer_exit", "consumer_exit",
                                                     "summary_exit", "error"]} | {"output": str(output)}))
    return 0 if success else 130 if interrupted else 2


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--_remote":
        return remote_main(json.loads(argv[1]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh", required=True, help="existing trusted SSH alias/hostname")
    parser.add_argument("--user", help="destination account, passed using SSH -l; jump uses its config")
    parser.add_argument("--remote-python", default="python3",
                        help="existing Python 3 command or exact remote interpreter path; no install")
    parser.add_argument("--output", required=True, type=Path, help="new private session envelope")
    parser.add_argument("--node", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--label", default="unlabeled", help="operator-supplied label; never inferred")
    parser.add_argument("--duration", type=positive_seconds, default=30.0)
    parser.add_argument("--baud", type=int, choices=BAUDS, default=115200)
    parser.add_argument("--device", help="exact remote /dev/serial/by-id/ entry; otherwise require one")
    parser.add_argument("--reset", choices=("none", "esp32-rts"), default="none",
                        help="optional reset for identified classic ESP32 UART auto-reset circuits")
    parser.add_argument("--jump", help="trusted jump alias; uses its existing known-hosts trust")
    parser.add_argument("--known-hosts", type=Path, help="existing target known-hosts file")
    parser.add_argument("--timeout", type=positive_seconds,
                        help="local setup/capture/summary bound; default duration + 45 seconds")
    args = parser.parse_args(argv)
    try:
        return run_capture(Config(**vars(args)))
    except (OSError, ValueError) as exc:
        print("remote-capture: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
