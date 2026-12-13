# CSI Lab application plan

## Overview

CSI Lab is a reproducible ESP32 Wi-Fi channel state information experiment harness.
The intended progression is reliable capture, a presence/motion baseline, body
orientation experiments, and later research into recognizing enrolled volunteers.
Start with one receiver and an ordinary access point; add spatially separated
receivers only when measurements justify the added complexity.

The implemented application is a Python CLI for importing ESP-CSI text logs and
reporting capture quality. Synthetic fixtures exercise that pipeline. No real CSI
capture, sensing classifier, trained pose model, or physical accuracy result has
been established here. Exact board chip and installed firmware remain unverified.

This plan records the application design and discussed roadmap. Pending phases are
not work admission or permission to flash boards, open serial ports, attach USB/IP,
restart services, or collect participant data. The current documentation repair
does not authorize those actions; later execution follows its owning bead's scope.

Use the [README](../../README.md) to start, [notes](../notes/README.md) for settled
decisions, and [research](../research/README.md) for sources and their limitations.

## Architecture

```text
ESP-CSI receiver + AP                 Existing text log / synthetic fixture
        | optional serial                         |
        +---------------- capture CLI ------------+
                              |
                  new exclusive capture directory
                   raw.log + frames.jsonl + metadata.json
                              |
                         summarize CLI
                              |
                   quality JSON, grouped by source/PHY
                              |
                  later session-based experiments
```

The core uses Python 3.11+ and the standard library. The optional `serial` package
extra supplies pyserial for direct capture on the host that owns the USB device.
File/stdin import needs no third-party package and reads to EOF or a frame limit;
serial capture has a finite duration, defaulting to 30 seconds.

Keep raw bytes before interpreting them. Normalize valid CSV records separately
from rejection diagnostics, and inspect health before fitting a classifier. Use
device timestamps for within-stream sample timing; host ingest time describes
processing, especially for replayed files. Multiple boards have independent clocks.

Espressif ESP-CSI supplies the initial firmware path; no firmware is vendored here.
Spaxel already supplies firmware, recording, and localization work to inspect and
reuse where appropriate. Its binary recordings need an explicit adapter before
this CSV pipeline can read them; that adapter does not exist yet.

Managed bench packages/services belong in `declarative-config` through its NixOS
and GitOps flow. Local logs, inventory, labels, and captures stay in ignored `data/`
or task-specific scratch storage. Only synthetic fixtures belong in Git.

## Components

| Component | Current responsibility | State |
| --- | --- | --- |
| [`csi_lab/cli.py`](../../csi_lab/cli.py) | Exclusive capture output, file/stdin/optional serial input, metadata and exit status; summary command | Implemented; serial board path unverified |
| [`csi_lab/parser.py`](../../csi_lab/parser.py) | Header-aware ESP-CSI CSV validation and normalized samples | Implemented |
| [`csi_lab/quality.py`](../../csi_lab/quality.py) | Source/PHY grouping, device timing, counter gaps, amplitude statistics | Implemented |
| [`tools/probe_host.py`](../../tools/probe_host.py) | Non-invasive host USB/tool/module inventory | Implemented; no serial probing |
| [`tests/test_csi.py`](../../tests/test_csi.py) and [`examples/synthetic.csv`](../../examples/synthetic.csv) | Parser, diagnostics, capture failure and overwrite checks | Synthetic verification only |
| Firmware provisioning and board recovery | Identify chip, preserve firmware/configuration, build pinned ESP-CSI receiver | Pending hardware session |
| Feature extraction and sensing models | Presence/motion, orientation, later enrolled identity | Not implemented |
| Multi-node transport and alignment | Remote USB access, capture coordination, timing interpretation | Design only |

Keep the existing runbooks authoritative for commands: [bench](../bench.md),
[capture](../capture.md), [experiments](../experiments.md), and
[remote USB](../remote-usb.md). Extend them when an implementation changes behavior.

## Data Models

Each capture directory represents one node, session, and labeled condition. Creation
is exclusive: existing directories, including empty ones, are refused. This keeps
one run from replacing another run's evidence.

| Artifact | Stored data and semantics |
| --- | --- |
| `raw.log` | Exact consumed bytes, including boot noise, malformed rows, and partial input |
| `frames.jsonl` | One valid normalized frame per line: source fields, CSI integers, amplitude, device timestamp, ingest time, node/session/label, synthetic flag |
| `metadata.json` | Schema/tool version, source, start/end/status, synthetic flag, counts, rejection reasons, and stop/error information |
| `quality.json` | Optional saved `summarize` output; source groups, timing, counter diagnostics, and descriptive amplitudes |

The parser accepts even-length signed 16-bit exported integer arrays matching
`len`, preserving the ordinary imaginary/real order and original source strings.
Firmware can apply gain compensation, so exported values need not be the original
radio buffer. `first_word_invalid` (or legacy `first_word`) excludes the first four
entries from derived amplitudes while retaining them in raw/normalized data.
Statistics preserve original pair indices; these are not physical subcarrier maps.
Special chip-specific packed encodings are not decoded.

Headers may reorder columns or repeat after reboot. Headerless input assumes the
legacy 25-column schema, which cannot disambiguate every firmware variant. Invalid
CSV, arrays, lengths, flags, and timestamps are counted as malformed records.

Quality groups separate source address, channels, payload length, and relevant PHY
fields. Timing accepts plausible 32-bit device timestamp wraps; resets/reordering
make timing unavailable. Counter gaps are observed record gaps, not RF packet-loss
measurements. Summary currently loads a recording into memory: bound pilot runs.

Future session manifests need pseudonymous participant IDs when relevant, room
coordinates, receiver/AP placement, channel/bandwidth, expected packet rate,
firmware/host revisions, and changes between sessions. These are currently protocol
requirements in [experiments](../experiments.md), not a new implemented schema.

## Implementation Phases

### 1. Capture and documentation bootstrap — implemented

The CLI, synthetic fixture, optional serial integration, read-only host probe, and
operational guides exist. Prior bootstrap verification reported all 11 unit tests
passing on codinghome and bench, plus synthetic capture/summary checks. That evidence
establishes software behavior on synthetic data, not hardware readiness.

Acceptance for the existing bootstrap is the required unit command and README
synthetic capture/summary sequence passing, with exact raw-byte retention, explicit
synthetic metadata, rejection counts, grouped quality output, and refusal to
overwrite a prior capture. Record actual verification on the owning bead.

### 2. Identify, preserve, provision, and capture one board — pending

The [read-only inventory](../bench.md) found an Espressif native USB JTAG/serial
device; USB identity alone does not establish its exact chip or firmware. During
an authorized hardware session, identify it, preserve its recovery image/config,
and select the compatible ESP-IDF target and pinned ESP-CSI receiver revision.

Acceptance: record chip, board identity, recovery artifact location, firmware hash,
upstream/IDF revisions, and private configuration provenance; capture direct USB
CSI with nonzero valid frames and inspect malformed counts, source/PHY stability,
device timing, and counter gaps. Keep real artifacts local and document limitations.
Successful flashing alone is not capture acceptance.

### 3. Presence/motion baseline — pending

Collect empty-room and walking blocks with fixed placement over at least five
separately started sessions, following the [protocol](../experiments.md). Define
the useful false-positive/false-negative target before tuning; this is a decision
still needed for the hardware experiment.

Acceptance: a reproducible amplitude-based baseline and held-out-session report
with session counts, conditions, code/firmware revisions, false-positive and
false-negative rates, and the declared target result, including failures.

### 4. Orientation classification and held-out evaluation — pending

Begin with four facing directions at one marked position, randomized 30-second
blocks, transition periods excluded, and at least five sessions including another
day. Split complete sessions before windowing and fit preprocessing on training
sessions only. Then test different positions and a held-out location.

Acceptance: compare a reproducible classifier with majority-class and balanced
25% chance references; report macro F1, confusion matrix, session-level uncertainty,
no-person/shuffled-label controls, and untouched test results. The existing suggested
pilot gate is macro F1 of at least 0.60 at the fixed position, to predeclare before
tuning. Passing establishes only the tested conditions, not general pose or heading.

### 5. Multi-node access and recovery — pending

Validate one remote USB board before expanding receiver placement. Prefer wired
management transport and stable device identities. USB-over-LAN enables flashing,
serial access, and recovery; spatial RF diversity comes from receiver placement,
and neither mechanism synchronizes device clocks.

Acceptance follows the [one-board trial](../remote-usb.md): repeat chip queries,
approved flash/reset/re-enumeration, 30-minute capture against a direct-USB baseline,
and recovery after network/USB interruption and planned host reboot. Implement
managed bench changes in `declarative-config`. Compare one-link and multi-link
sensing on the same held-out sessions before claiming an improvement.

### 6. Enrolled identity research — pending

Treat recognition of enrolled volunteers separately from presence detection.
Only after useful capture and baseline evidence, define a consented repeated-walk
protocol across days with unknown-person trials and a declared rejection rule.

Acceptance: session/day-held-out confusion matrices and false accept/reject rates,
unknown-person rejection results, participant/session counts, and documented room
and placement limits. No identity model or supporting dataset currently exists here.

## Open Questions

- Which exact ESP32 chip/board and firmware are installed, and what recovery and
  ESP-IDF requirements apply? Resolve before provisioning or relying on this device.
- Can the chosen AP/receiver placement sustain useful, stable CSI groups and timing?
  Direct USB pilot evidence must answer this before model selection.
- Which firmware path best reuses Espressif and Spaxel after inspecting active code
  and real hardware evidence? A Spaxel format adapter requires a deliberate decision.
- What false-positive/false-negative target makes presence useful in this room, and
  should the suggested orientation pilot gate be adopted before data collection?
- Does orientation survive changes in session, location, participant, and room state?
  Report those separately instead of extrapolating from adjacent frames.
- Which available remote USB host, device identity, and reset/recovery path work for
  this board? End-to-end USB/IP and remote flashing remain untested.
- Is enrolled identity useful and separable under the intended conditions, and what
  consent, local retention, and unknown-rejection protocol should govern that study?
