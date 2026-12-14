# Host-local capture through SSH

`tools/remote_capture.py` runs the original CSV importer and quality summary on
the controlling host, while a standard-library reader opens the board on its
USB host. It requires Python 3.11+ and OpenSSH locally, Python 3.11+ on the remote
Linux host, and existing root SSH access or noninteractive `sudo` access to that
Python. It installs no packages and changes no services, groups or configuration.
If Python is not on the target PATH, `--remote-python` accepts an exact existing
absolute interpreter path, such as a cached Nix closure's `bin/python3`. Relative
paths and command strings are rejected; spaces and shell metacharacters in an
absolute path remain one quoted executable argument. The interpreter must be a
trusted Python 3.11+ runtime readable by the root invocation as well.

The command records real data, labeled `unlabeled` by default. It does not infer
empty-room ground truth from silence, nighttime, or the absence of an operator.
Only supply `--label` when the experiment operator has established that label.
Receivers in different rooms are separate environments; SSH transport does not
align their radio clocks or turn them into a calibrated localization array.

## First capture

Run from the CSI Lab repository on the controlling host. The destination must
be new, even if an existing directory is empty:

```bash
python3 tools/remote_capture.py --ssh minisforum --baud 460800 --duration 30 \
  --node minisforum-rx-01 --session minisforum-unlabeled-01 \
  --output data/minisforum-unlabeled-01
```

Match firmware console settings: the original classic ESP32 UART0 profile uses
460800, while native USB Serial/JTAG uses nominal 115200. The latter is not a
physical UART throughput limit. Opening a serial port can reset a board through
its driver; use a known board with a preserved recovery backup and no active
serial consumers. This command never flashes, erases, or queries eFuses.

For an identified classic ESP32 UART board with the usual DTR/RTS auto-reset
circuit, `--reset esp32-rts` selects read/write access, explicitly configures 8N1
with no flow control, deasserts DTR, pulses RTS for 100 ms and releases it before
recording. RTS is released even if the pulse is interrupted; input is not flushed.
The reset mode and completion event are recorded. The default is `--reset none`;
native USB and unrelated serial devices do not use this UART reset mode. Every
profile explicitly selects 8N1/no flow rather than inheriting parity, stop-bit or
hardware-flow settings from a previous user of the port.

This mode makes the previously successful Pi reset/setup sequence repeatable.
The earlier non-reset filtered Pi attempt recorded only a numeric fragment, while
a separate cached-pyserial reset/setup diagnostic restored 152 valid frames. That
comparison changed several setup variables and does not isolate a single cause.

Without `--device`, the remote `/dev/serial/by-id/` directory must contain exactly
one entry. The entry must be a symlink to a character device named `ttyUSB*` or
`ttyACM*`. Multiple entries fail rather than choosing the first. To select a
specific stable entry, pass its exact remote path:

```bash
python3 tools/remote_capture.py --ssh lenovo --baud 115200 --duration 30 \
  --device /dev/serial/by-id/REPLACE_WITH_EXACT_ENTRY \
  --node lenovo-rx-01 --session lenovo-unlabeled-01 \
  --output data/lenovo-unlabeled-01
```

## Existing host trust and a jump host

Hostnames and configured SSH aliases are accepted; options, shell commands and
`user@host` strings are rejected. Use `--user coding` to choose a destination
account with SSH `-l`, including when `--ssh` is an IP address rather than an
alias. Other user/port/hostname details can use the existing SSH configuration.
Host keys must already be trusted: the command sets
`StrictHostKeyChecking=yes`, `BatchMode=yes`, disables agent forwarding and
connection multiplexing, and refuses interactive authentication. It never accepts
or adds a new host key.

For a target reachable through an existing trusted jump alias:

```bash
python3 tools/remote_capture.py --ssh pi --user coding --jump bench \
  --known-hosts /path/to/already-verified-pi-known-hosts \
  --remote-python /nix/store/REPLACE_WITH_EXISTING_PYTHON/bin/python3 \
  --baud 460800 --reset esp32-rts --duration 30 --node pi-rx-01 --session pi-unlabeled-01 \
  --output data/pi-unlabeled-01
```

`--known-hosts` must name an existing file and applies to the destination. The
jump independently uses its existing SSH host trust with the same strict,
noninteractive and no-agent-forwarding settings. No host routing, DNS, USB/IP,
SSH configuration or persistent forwarding is created. Parameters are passed as
argument arrays or shell-quoted JSON, including paths and operator labels.

## Ownership, bounds and failure evidence

Before opening a port, a root-level `/proc` FD scan checks every visible process.
A holder, inaccessible descriptor or unavailable scan fails closed. After opening,
the reader immediately requests `TIOCEXCL` and repeats the scan excluding its own
descriptor. It saves the existing terminal attributes, uses raw nonblocking TTY
I/O, and restores the attributes in `finally` before closing. Privileged processes
can bypass kernel exclusivity; do not start another root serial user concurrently.

The remote read window lasts the requested positive finite duration. The reader
rechecks its deadline after `select` and initiates no new read once it expires.
An already-read chunk has a fixed drain deadline two seconds beyond the read
deadline. That allowance is global, never renewed per chunk, and does not permit
additional serial reads. Completion evidence records both the requested read
window and two-second drain allowance; elapsed time can include that final drain.
Host backpressure beyond the drain deadline remains an explicit failure, with
partial sent-byte counts retained. Remote setup/capture/drain also has a
`duration + 30 seconds setup grace + 2 seconds drain` alarm. TERM/HUP/INT are handled through the restoration
path. Abrupt host loss or SIGKILL cannot provide a restoration acknowledgement.

The local setup/capture/summary wall bound defaults to `duration + 45 seconds`;
`--timeout` overrides it. On timeout the producer process group is stopped first,
closing its output pipe. The importer then gets up to two seconds to consume
natural EOF and flush even a final unterminated `readline` buffer. Only if it
remains running is it interrupted, with two seconds each for INT/KILL escalation.
This keeps the previous six-second maximum consumer cleanup budget (plus the
producer's existing six seconds), rather than interrupting immediately or adding
an unbounded drain. Available raw bytes and metadata remain preserved; forced
termination beyond those bounds cannot claim a complete stream. No boundary is trimmed or
repaired: partial first/final rows and malformed internal rows stay in `raw.log`.

The reader also checks its output pipe about once a second and stops if the
controller has gone, so a silent board does not hold its port until the deadline.

Success requires producer, original capture and summary exit codes all zero,
a remote terminal-restoration acknowledgement, and equality between remote bytes
read, remote bytes sent and local raw-file size. A successful consumer cannot hide
an SSH/producer failure. Valid frames with malformed neighbors can still produce
exit zero under the original importer contract; inspect rejection counts and
transport counters before using a session. A zero-frame capture fails.
The original summary loads a recording into memory; keep pilot sessions bounded.

## Output envelope

All files are private (0600) inside a new private directory (0700):

| Path | Meaning |
| --- | --- |
| `request.json` | Requested host, labels, console settings and exact subprocess arguments |
| `producer-source.py` | Exact original reader/controller source transported over stdin; SHA-256 recorded |
| `producer.stderr` | SSH errors and structured ownership/completion evidence; no CSI rows |
| `capture-cli.log` | Original importer's status and counts |
| `capture/raw.log` | Exact received bytes, including rejected records and incomplete boundaries |
| `capture/frames.jsonl`, `capture/metadata.json` | Original normalized frames and importer metadata |
| `quality.json`, `summary.stderr` | Original summary and summary errors, when time and metadata permit |
| `transport.json` | Final overall status, independent exit codes, byte-count and restoration checks |

Read `transport.json` first: importer metadata can say `completed` for a useful
partial stream even when the overall SSH capture failed. Failure evidence is kept;
choose another output path for the next run. Device identifiers, source MACs and
operator labels remain in ignored local artifacts; stdout prints only status and
exit codes. The command is an acquisition tool, not a people detector or physical
ground-truth collector.

## Verification

```bash
python3 -m unittest discover -s tests -p test_remote_capture.py -v
python3 -m unittest discover -s tests -v
```

The transport tests use explicitly synthetic fixtures, mocked SSH, real local
import/summary processes, timeout/failure cases and mocked terminal operations.
They prove software contracts rather than hardware reception. Real regressions
must be recorded separately with the firmware, host, baud and full output path.

On 2026-12-14, the first controller regression on Minisforum's original v0.1.2
UART0 firmware ran for 30.005 seconds at 460800. Producer, importer and summary
all exited zero; terminal restoration was acknowledged and all 102280 bytes read
remotely matched the sent/local raw-file byte count. There were 131 valid frames,
10 source/PHY groups and one malformed final partial row at the capture deadline.
The partial row remained in the raw log. The ordinary 25.230-second diagnostic
interval had 110 candidates/emitted records and zero new queue drops, under
uncontrolled ambient load. The session was real and explicitly `unlabeled`.
Private evidence is in `data/remote-capture-minisforum-v012-regression-20261214/`.

Independent platform checks then found two safe setup failures: Bench required
an exact by-id choice because enumeration was not unique, and Pi had no default
`python3` command. The latter motivated the explicit cached-interpreter option;
its argument contract is tested separately. The Minisforum execution predates
only that launcher/configuration option. Jump/native-USB acceptance belongs to
their separately recorded hardware regressions, not to the synthetic tests or
the Minisforum result above.

A later Bench exact-device trial exposed a controller deadline defect: the old
shared read/write deadline rejected the last five bytes of an already-read chunk
as backpressure at the normal read-window boundary. Its failed raw/evidence remain
under `data/controller-regressions-20261214/bench-explicit/`. The reader now uses
the separate fixed drain allowance above, with tests for a last chunk crossing
the read deadline, a late `select` wakeup, and genuine drain backpressure. Byte
equality and failure checks are preserved; hardware acceptance of that change
requires the separately recorded repeat trial.

An independent full-suite run also exposed an importer cleanup race: immediate
SIGINT after terminating the producer could discard its final buffered partial
line before EOF reached the original importer. Cleanup now waits for natural EOF
as described above. Deterministic ordering tests cover grace before interruption;
the real-process timeout fixture synchronizes on proof that its complete synthetic
payload was queued and still requires byte-for-byte raw preservation.

The final integrated suite passed 67 tests on codinghome and Bench. The explicit
reset controller also passed a real 60-second filtered Pi trial: 994 valid frames,
one source/PHY group, no internal malformed rows or watchdog events, and exact
471,605-byte read/sent/raw agreement. Ordinary diagnostic deltas were 910 selected
candidates/emitted records with zero queue drops. Startup encoding noise and the
final partial row remain in the original raw file. Private evidence is under
`data/hardware/pi-esp32-v0.1.3-filtered-20261214/controller-reset-60s/`.
The current native-USB Bench v0.1.3 controller repeat also passed: 904,680 bytes,
1,236 valid frames, one early internal joined row and one final partial row. It
retained 28 / 1,041 selected-candidate queue drops (2.69%) in the regular report
interval. Byte transport success is separate from application framing and drops.
The single 30-minute Pi follow-up also passed transport/acquisition checks: 29,691
valid frames, exact 14,088,007-byte accounting, zero internal malformed records,
zero task-watchdog/fatal markers and zero selected-candidate queue drops across
the ordinary 1,799.55-second diagnostic span. One startup encoding error remains.
The source stayed fixed while three broad PHY signatures occurred; analysis keeps
their compatible groups separate. DNS and camera health checks passed. Private
evidence is under `data/hardware/pi-esp32-v0.1.3-filtered-20261214/soak-verification/`.
These are acquisition observations, not person-detection results.
