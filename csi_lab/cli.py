"""Command line capture with exclusive output ownership and raw byte preservation."""

import argparse
import json
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .parser import CSIParser
from .quality import summarize
from .evaluate import evaluate


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def input_stream(args):
    if args.port:
        try:
            import serial
        except ImportError as exc:
            raise ValueError("serial capture requires: pip install '.[serial]'") from exc
        with serial.Serial(args.port, args.baud, timeout=0.25) as source:
            yield source
    elif args.input == "-":
        yield sys.stdin.buffer
    else:
        with Path(args.input).open("rb") as source:
            yield source


def capture(args) -> int:
    output = Path(args.output)
    # exist_ok=False also refuses an empty directory or a symlink.
    output.mkdir(parents=True, exist_ok=False)
    counts = Counter({"lines": 0, "header": 0, "noise": 0, "malformed": 0, "frame": 0})
    errors = Counter()
    metadata = {"schema_version": 1, "tool_version": __version__,
                "session": args.session, "node": args.node, "label": args.label,
                "synthetic": args.synthetic, "started_at": utc_now(),
                "input": {"kind": "serial" if args.port else "stdin" if args.input == "-" else "file",
                          "source": args.port or args.input,
                          "baud": args.baud if args.port else None},
                "host_timestamp_semantics": "time line was ingested by this process, not RF reception time",
                "csi_sample_semantics": "signed int16 exported samples; firmware may apply gain compensation",
                "status": "running", "counts": dict(counts)}
    metadata_path = output / "metadata.json"

    def save_metadata():
        # Atomic replacement keeps readers from observing a truncated JSON file.
        temporary = output / "metadata.json.tmp"
        temporary.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        temporary.replace(metadata_path)

    save_metadata()
    parser = CSIParser()
    exit_code = 0
    started = time.monotonic()
    try:
        with (output / "raw.log").open("xb") as raw, (output / "frames.jsonl").open("x", encoding="utf-8") as normalized:
            with input_stream(args) as source:
                # pyserial may return partial lines on timeout. Buffer them until
                # newline; preserve every byte even if duration ends mid-line.
                pending = b""

                def process(line):
                    counts["lines"] += 1
                    try:
                        decoded = line.decode("utf-8")
                    except UnicodeDecodeError:
                        counts["malformed"] += 1
                        errors["invalid_utf8"] += 1
                        return
                    result = parser.parse(decoded)
                    counts[result.kind] += 1
                    if result.error:
                        errors[result.error] += 1
                    if result.frame is not None:
                        record = {"schema_version": 1, "line_number": counts["lines"],
                                  "host_received_at": utc_now(), "node": args.node,
                                  "label": args.label, "session": args.session,
                                  "synthetic": args.synthetic, **result.frame}
                        normalized.write(json.dumps(record, separators=(",", ":")) + "\n")
                        normalized.flush()

                while True:
                    if args.port and time.monotonic() - started >= args.duration:
                        metadata["stop_reason"] = "duration"
                        break
                    chunk = source.readline()
                    if not chunk:
                        if args.port:
                            continue
                        metadata["stop_reason"] = "end_of_input"
                        break
                    raw.write(chunk)
                    raw.flush()  # A live reader tails this file while capturing.
                    pending += chunk
                    if pending.endswith(b"\n"):
                        process(pending)
                        pending = b""
                    if args.max_frames and counts["frame"] >= args.max_frames:
                        metadata["stop_reason"] = "max_frames"
                        break
                if pending:
                    process(pending)
        metadata["status"] = "completed" if counts["frame"] else "failed"
        if not counts["frame"]:
            metadata["error"] = "no_valid_frames"
            exit_code = 2
    except KeyboardInterrupt:
        metadata["status"] = "interrupted"
        metadata["stop_reason"] = "keyboard_interrupt"
        exit_code = 130
    except Exception as exc:
        metadata["status"] = "failed"
        # Error text from a port or path failure is useful; no raw row is included.
        metadata["error"] = str(exc)
        exit_code = 2
    finally:
        metadata.update({"ended_at": utc_now(), "counts": dict(counts), "parse_errors": dict(errors)})
        save_metadata()
    print(json.dumps({"output": str(output), "status": metadata["status"],
                      "counts": dict(counts), "error": metadata.get("error")}, indent=2))
    return exit_code


def positive_int(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return result


def positive_float(value):
    result = float(value)
    if not 0 < result < float("inf"):
        raise argparse.ArgumentTypeError("must be finite and positive")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Capture CSI logs, inspect quality, and score supplied labels and coordinates.")
    subcommands = parser.add_subparsers(dest="command", required=True)
    command = subcommands.add_parser("capture", help="capture CSV into a new directory")
    sources = command.add_mutually_exclusive_group(required=True)
    sources.add_argument("--input", help="CSV/log path, or - for stdin")
    sources.add_argument("--port", help="serial port (opening may reset the board)")
    command.add_argument("--baud", type=positive_int, default=115200)
    command.add_argument("--duration", type=positive_float, default=30.0,
                         help="serial capture seconds (default: 30; file/stdin read to EOF)")
    command.add_argument("--max-frames", type=positive_int)
    command.add_argument("--output", required=True, help="new output directory; existing paths are refused")
    command.add_argument("--node", required=True)
    command.add_argument("--label", required=True)
    command.add_argument("--session", required=True)
    command.add_argument("--synthetic", action="store_true", help="mark this capture as synthetic")
    summary = subcommands.add_parser("summarize", help="emit quality JSON for a capture directory")
    summary.add_argument("directory", type=Path)
    evaluation = subcommands.add_parser("evaluate", help="score supplied labels/coordinates; does not infer CSI positions")
    evaluation.add_argument("--truth", type=Path, required=True)
    evaluation.add_argument("--predictions", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "capture":
            return capture(args)
        if args.command == "evaluate":
            print(json.dumps(evaluate(args.truth, args.predictions), indent=2, allow_nan=False))
            return 0
        print(json.dumps(summarize(args.directory), indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"csi-lab: {exc}", file=sys.stderr)
        return 2
