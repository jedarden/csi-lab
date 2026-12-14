"""Synthetic/mocked transport contracts, never hardware or sensing evidence."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import shlex
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import remote_capture as remote


ROOT = Path(__file__).resolve().parents[1]
REAL_POPEN = subprocess.Popen


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="csi-remote-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config = remote.Config("synthetic-host", self.root / "capture", "synthetic-node",
                                    "synthetic-session", duration=0.1,
                                    label="synthetic-unit-fixture", timeout=10)
        self.fixture = (ROOT / "examples/synthetic.csv").read_bytes() + b"\xff\r\nCSI_DATA,partial"

    def run_mock_transport(self, config=None, data=None, exit_code=0, restored=True,
                           byte_adjustment=0, sleep=0, summary_exit_code=None,
                           synchronize_ready=False):
        data = self.fixture if data is None else data
        event = remote.EVENT_PREFIX + json.dumps({
            "schema_version": 1, "event": "complete", "exit_code": exit_code,
            "termios_restored": restored, "sent_bytes": len(data) + byte_adjustment,
            "read_bytes": len(data) + byte_adjustment})
        ready = self.root / "synthetic-producer-ready"
        mark_ready = ("pathlib.Path(" + repr(str(ready)) + ").write_text('ready'); "
                      if synchronize_ready else "")
        script = ("import os,sys,time,pathlib; data=" + repr(data) + "; "
                  "sys.stdout.buffer.write(data);sys.stdout.buffer.flush(); "
                  + mark_ready +
                  f"time.sleep({sleep!r}); "
                  "print(" + repr(event) + ",file=sys.stderr,flush=True); "
                  f"raise SystemExit({exit_code})")
        children = []

        def popen(command, *args, **kwargs):
            producer = command[0] == "ssh"
            if producer:
                command = [sys.executable, "-c", script]
            elif summary_exit_code is not None and "summarize" in command:
                command = [sys.executable, "-c", f"raise SystemExit({summary_exit_code})"]
            child = REAL_POPEN(command, *args, **kwargs)
            children.append(child)
            if producer and synchronize_ready:
                deadline = time.monotonic() + 3
                while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(.005)
                self.fixture_ready_at = time.monotonic() if ready.exists() else None
            return child

        with patch.object(remote.subprocess, "Popen", side_effect=popen), redirect_stdout(io.StringIO()):
            code = remote.run_capture(config or self.config)
        return code, children

    def test_exact_bytes_and_operator_labels_survive_real_original_cli(self):
        marker = self.root / "MUST_NOT_EXIST"
        text = f"-person's room; $(touch {marker})\nsecond line"
        config = replace(self.config, node=text, label=text, session=text)
        code, children = self.run_mock_transport(config)
        self.assertEqual(code, 0)
        self.assertTrue(all(child.poll() is not None for child in children))
        self.assertFalse(marker.exists())
        self.assertEqual((config.output / "capture/raw.log").read_bytes(), self.fixture)
        metadata = json.loads((config.output / "capture/metadata.json").read_text())
        self.assertEqual((metadata["node"], metadata["label"], metadata["session"]), (text, text, text))
        self.assertGreater(metadata["counts"]["malformed"], 0)
        evidence = json.loads((config.output / "transport.json").read_text())
        self.assertTrue(evidence["restoration_and_byte_count_verified"])
        self.assertEqual(evidence["raw_bytes"], len(self.fixture))
        for path in config.output.rglob("*"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o700 if path.is_dir() else 0o600)

    def test_failed_producer_is_not_hidden_by_successful_consumer_or_summary(self):
        code, _ = self.run_mock_transport(exit_code=17)
        result = json.loads((self.config.output / "transport.json").read_text())
        self.assertEqual(code, 2)
        self.assertEqual((result["producer_exit"], result["consumer_exit"], result["summary_exit"]),
                         (17, 0, 0))
        self.assertEqual((self.config.output / "capture/raw.log").read_bytes(), self.fixture)

    def test_empty_capture_fails_even_when_transport_succeeds(self):
        code, _ = self.run_mock_transport(data=b"")
        result = json.loads((self.config.output / "transport.json").read_text())
        self.assertEqual(code, 2)
        self.assertEqual((result["producer_exit"], result["consumer_exit"]), (0, 2))

    def test_summary_failure_remains_distinct(self):
        code, _ = self.run_mock_transport(summary_exit_code=9)
        result = json.loads((self.config.output / "transport.json").read_text())
        self.assertEqual(code, 2)
        self.assertEqual((result["producer_exit"], result["consumer_exit"], result["summary_exit"]),
                         (0, 0, 9))

    def test_missing_restoration_or_byte_mismatch_fails(self):
        for index, parameters in enumerate([{"restored": False}, {"byte_adjustment": 1}]):
            config = replace(self.config, output=self.root / str(index))
            code, _ = self.run_mock_transport(config, **parameters)
            result = json.loads((config.output / "transport.json").read_text())
            self.assertEqual(code, 2)
            self.assertFalse(result["restoration_and_byte_count_verified"])

    def test_wall_timeout_reaps_children_and_keeps_received_raw(self):
        config = replace(self.config, timeout=0.7)
        code, children = self.run_mock_transport(config, sleep=10, synchronize_ready=True)
        self.assertIsNotNone(self.fixture_ready_at, "synthetic producer never queued the complete fixture")
        self.assertLess(time.monotonic() - self.fixture_ready_at, 5)
        self.assertEqual(code, 2)
        self.assertTrue(all(child.poll() is not None for child in children))
        result = json.loads((config.output / "transport.json").read_text())
        self.assertTrue(result["timed_out"])
        self.assertEqual((config.output / "capture/raw.log").read_bytes(), self.fixture)

    def test_existing_directory_or_symlink_never_starts_ssh_or_overwrites(self):
        original = self.root / "existing"
        original.mkdir()
        (original / "sentinel").write_text("keep")
        link = self.root / "symlink"
        link.symlink_to(original, target_is_directory=True)
        for output in (original, link):
            with patch.object(remote.subprocess, "Popen") as popen:
                with self.assertRaises(FileExistsError):
                    remote.run_capture(replace(self.config, output=output))
                popen.assert_not_called()
        self.assertEqual((original / "sentinel").read_text(), "keep")
        self.assertEqual(sorted(p.name for p in original.iterdir()), ["sentinel"])


class TrustAndRemoteTests(unittest.TestCase):
    def test_explicit_uart_format_clears_inherited_stop_parity_and_flow(self):
        attrs = [0] * 7
        attrs[2] = (remote.termios.CSTOPB | remote.termios.PARENB |
                    remote.termios.PARODD | remote.termios.CRTSCTS)
        result = remote.uart_8n1_no_flow(attrs, 460800)
        self.assertEqual(result[2] & (remote.termios.CSTOPB | remote.termios.PARENB |
                                     remote.termios.PARODD | remote.termios.CRTSCTS), 0)
        self.assertEqual(result[2] & remote.termios.CSIZE, remote.termios.CS8)
        self.assertEqual(result[4:6], [remote.termios.B460800] * 2)

    def test_explicit_reset_deasserts_boot_then_pulses_and_releases_enable(self):
        events = []
        with patch.object(remote.fcntl, "ioctl", side_effect=lambda *a: events.append(a)), \
             patch.object(remote.time, "sleep", side_effect=lambda n: events.append(("sleep", n))):
            remote.reset_esp32_rts(7)
        self.assertEqual(events, [
            (7, remote.termios.TIOCMBIC, struct.pack("I", remote.termios.TIOCM_DTR)),
            (7, remote.termios.TIOCMBIS, struct.pack("I", remote.termios.TIOCM_RTS)),
            ("sleep", 0.1),
            (7, remote.termios.TIOCMBIC, struct.pack("I", remote.termios.TIOCM_RTS))])

    def test_interrupted_reset_still_releases_enable(self):
        with patch.object(remote.fcntl, "ioctl") as control, \
             patch.object(remote.time, "sleep", side_effect=InterruptedError("synthetic")):
            with self.assertRaises(InterruptedError):
                remote.reset_esp32_rts(8)
        self.assertEqual(control.call_args.args,
                         (8, remote.termios.TIOCMBIC, struct.pack("I", remote.termios.TIOCM_RTS)))

    def test_reset_mode_is_explicit_and_encoded_for_remote_side(self):
        config = remote.Config("synthetic", Path("unused"), "node", "session")
        def parameters(value):
            return json.loads(shlex.split(remote.ssh_command(value)[-1])[-1])
        self.assertEqual(parameters(config)["reset"], "none")
        self.assertEqual(parameters(replace(config, reset="esp32-rts"))["reset"], "esp32-rts")
        with self.assertRaises(ValueError):
            remote.ssh_command(replace(config, reset="arbitrary"))

    def run_deadline_fixture(self, *, late_select=False, blocked_drain=False):
        """Simulate a real read straddling its deadline without wall-clock sleeps."""
        clock = SimpleNamespace(now=0.0, writes=0)
        original = [0, 0, 0, 0, 0, 0, []]
        modified = [0, 0, 0, 0, 0, 0, []]
        payload = b"\x00\xff\r\nX"
        log = io.StringIO()

        def ready(read, write, _error, _timeout):
            if read:
                clock.now = 1.01 if late_select else .99
                return [51], [], []
            if blocked_drain and clock.writes:
                clock.now = 1 + remote.DRAIN_SECONDS + .01
                return [], [], []
            clock.now += .01
            return [], [1], []

        def read(_fd, _size):
            clock.now = 1.01  # Started before deadline, returned just afterward.
            return payload

        def write(_fd, data):
            clock.writes += 1
            return 2 if clock.writes == 1 else len(data)

        with patch.object(remote, "select_device", return_value=(Path("byid"), Path("tty"), 7)), \
                patch.object(remote, "scan_owners", return_value={"holders": [], "unreadable": 0}), \
                patch.object(remote.signal, "signal"), patch.object(remote.signal, "setitimer"), \
                patch.object(remote.os, "open", return_value=51), \
                patch.object(remote.os, "fstat", return_value=SimpleNamespace(st_rdev=7, st_mode=stat.S_IFCHR)), \
                patch.object(remote.os, "close"), patch.object(remote.os, "set_blocking"), \
                patch.object(remote.fcntl, "ioctl"), patch.object(remote.tty, "setraw"), \
                patch.object(remote.termios, "tcgetattr", side_effect=[original, modified]), \
                patch.object(remote.termios, "tcsetattr"), \
                patch.object(remote.time, "monotonic", side_effect=lambda: clock.now), \
                patch.object(remote.select, "select", side_effect=ready), \
                patch.object(remote.os, "read", side_effect=read) as reading, \
                patch.object(remote.os, "write", side_effect=write), redirect_stderr(log):
            code = remote.remote_main({"duration": 1, "baud": 115200})
            read_calls = reading.call_count
        completion = json.loads(log.getvalue().splitlines()[-1][len(remote.EVENT_PREFIX):])
        return code, completion, read_calls

    def test_last_chunk_straddling_read_deadline_drains_every_byte(self):
        code, completion, read_calls = self.run_deadline_fixture()
        self.assertEqual(code, 0)
        self.assertEqual(read_calls, 1)
        self.assertEqual((completion["read_bytes"], completion["sent_bytes"]), (5, 5))
        self.assertTrue(completion["termios_restored"])
        self.assertGreater(completion["elapsed_seconds"], 1)
        self.assertLess(completion["elapsed_seconds"], 1 + remote.DRAIN_SECONDS)

    def test_ready_select_after_read_deadline_does_not_read(self):
        code, completion, read_calls = self.run_deadline_fixture(late_select=True)
        self.assertEqual(code, 0)
        self.assertEqual(read_calls, 0)
        self.assertEqual((completion["read_bytes"], completion["sent_bytes"]), (0, 0))

    def test_drain_backpressure_timeout_preserves_partial_count_and_fails(self):
        code, completion, read_calls = self.run_deadline_fixture(blocked_drain=True)
        self.assertEqual(code, 2)
        self.assertEqual(read_calls, 1)
        self.assertEqual((completion["read_bytes"], completion["sent_bytes"]), (5, 2))
        self.assertIn("output_backpressure_timeout", completion["error"])
        self.assertTrue(completion["termios_restored"])

    def test_ssh_arguments_round_trip_without_shell_parameter_injection(self):
        with tempfile.TemporaryDirectory() as temporary:
            known = Path(temporary) / "known hosts 'trusted'"
            known.write_text("test public host key")
            device = "/dev/serial/by-id/usb-a 'quote'; $(never-execute)"
            config = remote.Config("pi", Path(temporary) / "out", "n", "s", jump="bench",
                                   known_hosts=known, device=device, user="coding")
            command = remote.ssh_command(config)
            remote_args = shlex.split(command[-1])
            self.assertEqual(remote_args[:3], ["python3", "-c", remote.LAUNCHER])
            self.assertEqual(json.loads(remote_args[3])["device"], device)
            proxy = next(a for a in command if a.startswith("ProxyCommand="))
            proxy_args = shlex.split(proxy.split("=", 1)[1])
            for args in [command, proxy_args]:
                for option in ["BatchMode=yes", "StrictHostKeyChecking=yes", "ForwardAgent=no",
                               "ControlPath=none", "ClearAllForwardings=yes"]:
                    self.assertIn(option, args)
            self.assertEqual(proxy_args[-1], "bench")
            self.assertEqual(command[command.index("-l") + 1], "coding")
            self.assertNotIn("-l", proxy_args)
            self.assertNotIn("StrictHostKeyChecking=no", command)

    def test_exact_remote_python_path_is_one_quoted_executable(self):
        interpreter = "/opt/Python runtime 'trusted';$(never-execute)/bin/python3"
        config = remote.Config("pi", Path("unused"), "n", "s", remote_python=interpreter)
        argv = shlex.split(remote.ssh_command(config)[-1])
        self.assertEqual(argv[0], interpreter)
        self.assertEqual(argv[1:3], ["-c", remote.LAUNCHER])
        self.assertEqual(len(argv), 4)
        for invalid in ["python3; touch bad", "relative/bin/python3", "/tmp/../bin/python3", "/tmp/a\nb"]:
            with self.assertRaises(ValueError):
                remote.validate_remote_python(invalid)

    def test_bad_alias_device_and_nonfinite_duration_rejected(self):
        for host in ["-oProxyCommand=bad", "host;echo bad", "a b", "a\nwhoami"]:
            with self.assertRaises(ValueError):
                remote.validate_alias(host)
        for device in ["/dev/ttyUSB0", "/dev/serial/by-id/../ttyUSB0", "relative"]:
            with self.assertRaises(ValueError):
                remote.validate_device(device)
        for user in ["root@host", "-oProxyCommand=bad", "a b"]:
            with self.assertRaises(ValueError):
                remote.ssh_command(remote.Config("pi", Path("unused"), "n", "s", user=user))
        for duration in ["nan", "inf", "-1", "0"]:
            with self.assertRaises(Exception):
                remote.positive_seconds(duration)

    def test_ambiguous_devices_fail_before_open(self):
        with patch.object(Path, "glob", return_value=[Path("a"), Path("b")]):
            with self.assertRaisesRegex(RuntimeError, "not_unique"):
                remote.select_device()

    def test_holder_or_unreadable_scan_never_opens_port(self):
        for scan in [{"holders": [{"pid": 1}], "unreadable": 0},
                     {"holders": [], "unreadable": 1}]:
            with patch.object(remote, "select_device", return_value=(Path("byid"), Path("tty"), 7)), \
                    patch.object(remote, "scan_owners", return_value=scan), \
                    patch.object(remote.signal, "signal"), patch.object(remote.signal, "setitimer"), \
                    patch.object(remote.os, "open") as opening, \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(remote.remote_main({"duration": .1, "baud": 115200}), 2)
                opening.assert_not_called()

    def test_read_failure_restores_termios_and_closes_exclusive_descriptor(self):
        original = [0, 0, 0, 0, 0, 0, []]
        modified = [0, 0, 0, 0, 0, 0, []]
        log = io.StringIO()
        with patch.object(remote, "select_device", return_value=(Path("byid"), Path("tty"), 7)), \
                patch.object(remote, "scan_owners", return_value={"holders": [], "unreadable": 0}), \
                patch.object(remote.signal, "signal"), patch.object(remote.signal, "setitimer"), \
                patch.object(remote.os, "open", return_value=51), \
                patch.object(remote.os, "fstat", return_value=SimpleNamespace(st_rdev=7, st_mode=stat.S_IFCHR)), \
                patch.object(remote.os, "close") as close, patch.object(remote.os, "set_blocking"), \
                patch.object(remote.fcntl, "ioctl") as ioctl, patch.object(remote.tty, "setraw"), \
                patch.object(remote.termios, "tcgetattr", side_effect=[original, modified]), \
                patch.object(remote.termios, "tcsetattr") as attributes, \
                patch.object(remote.select, "select", side_effect=OSError("read failure")), \
                redirect_stderr(log):
            self.assertEqual(remote.remote_main({"duration": .1, "baud": 115200}), 2)
            ioctl.assert_called_once_with(51, remote.termios.TIOCEXCL)
            self.assertEqual(attributes.call_args.args, (51, remote.termios.TCSANOW, original))
            close.assert_called_once_with(51)
        completion = json.loads(log.getvalue().splitlines()[-1][len(remote.EVENT_PREFIX):])
        self.assertTrue(completion["termios_restored"])

    def test_device_retarget_or_type_change_closes_before_exclusive_or_termios(self):
        for opened in [SimpleNamespace(st_rdev=8, st_mode=stat.S_IFCHR),
                       SimpleNamespace(st_rdev=7, st_mode=stat.S_IFREG)]:
            with patch.object(remote, "select_device", return_value=(Path("byid"), Path("tty"), 7)), \
                    patch.object(remote, "scan_owners", return_value={"holders": [], "unreadable": 0}), \
                    patch.object(remote.signal, "signal"), patch.object(remote.signal, "setitimer"), \
                    patch.object(remote.os, "open", return_value=51), \
                    patch.object(remote.os, "fstat", return_value=opened), \
                    patch.object(remote.os, "close") as close, patch.object(remote.fcntl, "ioctl") as ioctl, \
                    patch.object(remote.tty, "setraw") as raw, redirect_stderr(io.StringIO()):
                self.assertEqual(remote.remote_main({"duration": .1, "baud": 115200}), 2)
                ioctl.assert_not_called()
                raw.assert_not_called()
                close.assert_called_once_with(51)

    def test_timeout_escalates_past_ignored_term_and_reaps(self):
        from unittest.mock import Mock, call
        process = Mock(pid=123456)
        process.poll.side_effect = [None, 0]
        process.wait.side_effect = [subprocess.TimeoutExpired("synthetic-child", 3), 0]
        with patch.object(remote.os, "killpg") as kill:
            self.assertTrue(remote.stop_process(process))
        self.assertEqual(kill.call_args_list, [call(123456, signal.SIGTERM),
                                              call(123456, signal.SIGKILL)])

    def test_consumer_natural_eof_is_waited_before_any_interrupt(self):
        from unittest.mock import Mock
        process = Mock()
        process.poll.return_value = None
        process.wait.return_value = 0
        with patch.object(remote, "stop_process") as stop:
            self.assertTrue(remote.finish_consumer(process))
        process.wait.assert_called_once_with(timeout=remote.CONSUMER_EOF_GRACE_SECONDS)
        stop.assert_not_called()

    def test_consumer_interrupt_follows_bounded_eof_grace(self):
        from unittest.mock import Mock
        events = []
        process = Mock()
        process.poll.return_value = None

        def wait(*, timeout):
            events.append(("natural_eof_wait", timeout))
            raise subprocess.TimeoutExpired("synthetic-consumer", timeout)

        def stop(child, signum, grace_seconds):
            self.assertIs(child, process)
            events.append(("interrupt", signum, grace_seconds))
            return True

        process.wait.side_effect = wait
        with patch.object(remote, "stop_process", side_effect=stop):
            self.assertTrue(remote.finish_consumer(process))
        self.assertEqual(events, [("natural_eof_wait", 2.0), ("interrupt", signal.SIGINT, 2.0)])

    def test_output_backpressure_has_a_deadline(self):
        with patch.object(remote.time, "monotonic", side_effect=[0, 2]), \
                patch.object(remote.select, "select", return_value=([], [], [])), \
                patch.object(remote.os, "write") as write:
            with self.assertRaises(TimeoutError):
                remote.write_before_deadline(1, b"synthetic", 1)
            write.assert_not_called()

    def test_late_write_readiness_does_not_extend_drain_deadline(self):
        with patch.object(remote.time, "monotonic", side_effect=[0, 2]), \
                patch.object(remote.select, "select", return_value=([], [1], [])), \
                patch.object(remote.os, "write") as write:
            with self.assertRaises(TimeoutError):
                remote.write_before_deadline(1, b"synthetic", 1)
            write.assert_not_called()

    def test_short_writes_preserve_binary_bytes_and_progress(self):
        payload = b"\x00\xff\r\nX"
        progress = []
        with patch.object(remote.time, "monotonic", return_value=0), \
                patch.object(remote.select, "select", return_value=([], [1], [])), \
                patch.object(remote.os, "write", side_effect=[2, 3]) as write:
            self.assertEqual(remote.write_before_deadline(1, payload, 1, progress.append), 5)
        self.assertEqual(progress, [2, 3])
        self.assertEqual(bytes(write.call_args_list[0].args[1]), payload)
        self.assertEqual(bytes(write.call_args_list[1].args[1]), payload[2:])


if __name__ == "__main__":
    unittest.main()
