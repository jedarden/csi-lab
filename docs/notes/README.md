# Design decisions and experiment notes

The [application plan](../plan/plan.md) tracks implemented and pending work. This
index records settled project constraints; keep actual session notes and sensitive
artifacts in ignored `data/`, with verification evidence on the owning bead.

## Settled decisions

- Keep Python 3.11+ standard library as the core. Direct serial capture uses the
  optional `serial` extra; offline import remains usable without it.
- Preserve raw input bytes, printed CSI values, and source metadata. Validate signed
  16-bit arrays and honor `first_word_invalid` without modifying original samples.
  See [capture semantics](../capture.md) before interpreting pair statistics.
- Use exclusive output directories for node/session/condition captures. Mark
  generated recordings with `--synthetic`; never present them as hardware evidence.
- Separate source/channel/PHY groups. Derive sample timing from device timestamps;
  host ingest timestamps and counter gaps do not establish synchronization or RF loss.
- Begin with amplitude-based features and complete-session evaluation splits.
  Neighboring windows from one recording must remain in one split. No presence,
  orientation, identity, or pose capability is established by current synthetic tests.
- Inspect and reuse Espressif ESP-CSI and Spaxel before creating firmware or
  localization machinery. Spaxel binary import needs an explicit adapter.
- Keep real captures, participant labels, board backups, credentials, and machine
  inventories local. Commit only synthetic fixtures and non-sensitive documentation.
- Opening serial can reset hardware. Inventory did not authorize flashing, USB/IP
  attachment, or restarting paused bench services. Managed bench changes use
  `declarative-config` and its NixOS/GitOps flow.
- USB-over-LAN supports device access and recovery. Receiver placement supplies RF
  diversity; multiple ordinary ESP32s are not a phase-coherent antenna array.

## Where to record new evidence

- [Bench assessment](../bench.md): observed host/device readiness and firmware path.
- [Capture guide](../capture.md): supported format, artifacts, and diagnostic limits.
- [Experiment protocol](../experiments.md): labels, local session context, splits,
  controls, and sensing acceptance gates.
- [Remote USB guide](../remote-usb.md): topology and one-board recovery trial.

For each real session, record firmware/code revisions, receiver/AP placement,
environment changes, labels and transitions, capture quality, and the exact train/
test session split. Record outcomes, including failed checks, without committing
participant data. A design change should identify its evidence and update the plan;
roadmap entries alone do not authorize execution.
