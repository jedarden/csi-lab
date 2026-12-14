# CSI Lab

An original ESP32 Wi-Fi CSI system under development to detect people and large
pets, classify them, and locate them in 3D relative to calibrated nodes. The product
goal is straightforward deployment, guided setup, and an understandable live view
whose position estimates are supported by real measurements.

**Status:** capture/quality software and a [live labeling console](docs/console.md)
exist; hardware sensing and the 3D product UI are unfinished. Synthetic tests establish software behavior, not person/pet detection or
3D accuracy. All four boards on Bench, Minisforum, Pi and Lenovo have produced real
CSI with our original firmware. A selected Pi link passed a 30-minute controller
trial with zero observed queue drops or internal malformed records. Bench recovered after a separate native USB
reset/setup diagnostic; other trials still expose transport loss and rejected
records. The current priority
is people detection, beginning with controlled empty
versus occupied-room trials. The separate smallest-object study is deferred. No
object-size or body-part resolution has been measured. Individual recognition is excluded.

## Try it without hardware

Python 3.11+; the file-input workflow needs no third-party packages. From the repository:

```bash
python3 -m unittest discover -s tests -v
python3 -m csi_lab capture --input examples/synthetic.csv --output data/demo --node rx-01 --label empty --session demo --synthetic
python3 -m csi_lab summarize data/demo
python3 -m csi_lab evaluate --truth examples/evaluation-truth.synthetic.jsonl --predictions examples/evaluation-predictions.synthetic.jsonl
```

Capture directories are exclusive: choose another output directory for another run.
The synthetic fixture exercises ingestion; its numbers do not measure sensing accuracy.
Raw logs, normalized frames, metadata, and summaries belong in ignored `data/`.

## Collect a remote board

With an existing trusted SSH alias and a provisioned board, run from codinghome:

```bash
python3 tools/remote_capture.py --ssh minisforum --baud 460800 --duration 30 --node minisforum-rx-01 --session trial-01 --output data/trial-01
python3 -m csi_lab.presence extract data/trial-01/capture --output data/trial-01/features.json
```

The default label is `unlabeled`; extraction reports channel features with person
presence unknown. The [remote capture guide](docs/remote-capture.md) covers exact
device selection, native USB, Pi's cached Python runtime, failures and recovery.
Use the [people-trial protocol](docs/people-trials.md) for genuine empty/person labels.

## Watch live traces and label rooms

```bash
python3 -m csi_lab.console serve --tailnet           # real nodes from data/console/nodes.json
python3 -m csi_lab.console serve --demo --data data/console-demo   # SYNTHETIC, no hardware
```

The page shows each node's channel traces, capture quality and staleness, and
records your own reports of who is in each room. It does not detect people. The
[console guide](docs/console.md) covers access, labeling and export.

## Product approach

- Design the firmware, feature extraction, inference, interface, and experiments
  for this project. Use documented vendor APIs and standard dependencies; do not
  copy application code, models, interfaces, or feature lists from other projects.
- Calibrate node positions and mounting heights in meters. Prove localization
  against independent ground truth in all three axes before claiming 3D sensing.
- Keep original CSI samples and metadata, flag malformed records, and inspect capture
  quality before using data for any classifier. Amplitudes omit the first four values
  when the firmware flags `first_word_invalid`; raw data stays intact.
- Train and evaluate across separate recording sessions. A split of neighboring
  frames from one recording is not evidence that class or position estimates generalize.
- Add receivers in different positions when the first link is repeatable. Existing
  USB hosts can flash and capture their boards over SSH. USB-over-LAN is an optional
  device-access alternative; neither transport synchronizes the radios.
- Guide users through deployment, node enrollment, placement/calibration, and health
  checks. Display uncertain, missing, or stale estimates clearly rather than drawing
  an apparently precise occupant when the measurements cannot support one.

## What CSI measures

At 2.4 GHz the wavelength is about 12.5 cm (five inches). That is not a voxel size.
CSI measures the combined radio channel across subcarriers; it does not deliver a
cloud of body points. An eventual 3D marker represents an inferred position with
measured uncertainty. See the [original research protocol](docs/research/feasibility.md).

## Documentation

- [Application plan and implementation status](docs/plan/plan.md)
- [Design decisions and experiment notes](docs/notes/README.md)
- [Technical references and original research](docs/research/README.md)
- [Originality and provenance requirements](docs/notes/originality.md)
- [Offline class/coordinate evaluation](docs/evaluation.md)
- [Original acquisition firmware](firmware/README.md)
- [Smallest-object detectability study](docs/research/detectability.md)
- [First people-detection trials](docs/people-trials.md)
- [Original exploratory signal analysis](docs/presence.md)

Operational guides:

- [Live console and labeling](docs/console.md)
- [Bench setup and current capability assessment](docs/bench.md)
- [Capture format and serial usage](docs/capture.md)
- [Experiment protocol and acceptance gates](docs/experiments.md)
- [Remote USB and multi-node hardware plan](docs/remote-usb.md)

## Development and hosting

```bash
git clone https://git.ardenone.com/jedarden/csi-lab.git
cd csi-lab
python3 -m unittest discover -s tests -v
```

The [Forgejo repository](https://git.ardenone.com/jedarden/csi-lab) is the source
of truth and is marked public, although the Forgejo instance currently requires
sign-in for browsing and Git access. The public [GitHub mirror](https://github.com/jedarden/csi-lab)
is anonymously readable and receives server-side updates.
Push only to `origin` on Forgejo. Work is tracked using `bead` (bead-rs), with durable
checkpoints in `.beads/checkpoint/`. See [AGENTS.md](AGENTS.md) for project guidance.

MIT licensed. Commit only synthetic fixtures; real captures and participant labels
stay local by default.
