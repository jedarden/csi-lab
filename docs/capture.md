# Capturing and inspecting CSI

## Supported input

The parser reads line-oriented Espressif ESP-CSI CSV mixed with boot/log messages.
It uses the CSV header, including reordered columns and repeated headers after
reboot. It recognizes `id`/`seq` and `first_word`/`first_word_invalid`. Headerless
25-column input assumes the older `rx_state` schema; keep the header when possible
because a missing header cannot distinguish every historical variant.

Input must have a quoted JSON array of integer CSI samples, an even length matching
`len`, and a valid first-word flag. The export can include signed 16-bit integers
because newer Espressif examples apply gain compensation before printing. Source
field strings and printed samples are preserved; the export is not necessarily the
original unscaled radio buffer. The parser does not interpret special chip-specific
packed sample encodings, including the C5 forced-LLTF packed 12-bit mode.

The ordinary complex sample order is **imaginary, real**. When the firmware reports
the first word invalid, the first four exported entries are omitted from derived
amplitudes; they remain in the normalized samples and original log. Pair indices in
the summary refer to the original positions, so exclusions never shift indices.
This is not a map to physical subcarrier frequencies: guards, pilots, and training
field boundaries require chip/configuration-specific handling before modeling.

## Import a file

Run from the repository directory:

```bash
python3 -m csi_lab capture --input /path/to/receiver.log --output data/session-01/rx-01 --node rx-01 --label unlabeled --session session-01
python3 -m csi_lab summarize data/session-01/rx-01 > data/session-01/rx-01/quality.json
```

Use `--input -` for standard input. Add `--synthetic` for generated data. The command
consumes file/stdin to EOF unless `--max-frames` is set. Each output directory must
be new; an existing directory is refused without modifying its files.

## Optional direct serial capture

In a Python environment with package installation available:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install '.[serial]'
.venv/bin/python -m csi_lab capture --port /dev/serial/by-id/REPLACE_WITH_BOARD --baud 115200 --duration 30 --output data/session-02/rx-01 --node rx-01 --label unlabeled --session session-02
```

Run serial capture on the host that owns the USB device. Bench, Minisforum, Pi and
Lenovo each have a board; SSH can orchestrate their local serial producers without
USB/IP. Match the baud to the firmware: current classic ESP32 UART uses 460800;
native USB uses nominal 115200. A locally
attached board that still runs other firmware will not magically emit this format.
Opening a port may toggle reset lines; close other serial consumers first and use a
scheduled hardware session. The direct `--port` CLI path has not been exercised on
the board; measured SSH-producer captures enter the same importer through stdin.

The serial duration is finite by default (30 seconds). It does not impose a deadline
on file/stdin readers; a live stdin producer must end the stream itself. A Ctrl-C or
input error leaves available raw bytes and metadata with an incomplete/failed status.

## Capture artifacts

| File | Meaning |
| --- | --- |
| `raw.log` | Exact bytes consumed, including noise and rejected rows |
| `frames.jsonl` | Parsed CSI samples, source metadata, device timestamp, derived amplitude, host ingest time, node/session/label |
| `metadata.json` | Schema/tool version, input source, synthetic flag, counts, errors, start/end/status |
| `quality.json` | Optional saved `summarize` output |

File paths and source device addresses can appear in these artifacts. They are
local experiment data, excluded from Git by the `data/` rule.

## Reading the summary

The report groups frames by transmitter/source address, channel, payload length,
and relevant PHY fields rather than mixing incompatible measurements. Sample rate
and interval jitter use device microsecond timestamps, not the speed of offline
file ingestion. A plausible 32-bit wrap is handled; reset/reordered timestamps make
that group's timing unavailable. Cross-node timing alignment is not implemented.

Record-counter gaps are reported as gaps. They do **not** measure RF packet loss:
the firmware may number received records, and rejected logs also produce gaps.
Amplitude outputs are descriptive means and variation per complex pair; they are
not presence, orientation, location, or identity predictions.

Capture exits nonzero if no valid frames were found. Some malformed rows alongside
valid frames do not fail a capture; inspect the rejection counts. A quality report
can describe a partial/failed capture; check `capture_status`. Summary currently
loads a recording into memory, so use bounded pilot captures rather than continuous
multi-day recordings.
