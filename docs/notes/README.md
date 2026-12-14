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
  person/pet classification or 3D position capability is established by synthetic tests.
- The product objective is detection, person/large-pet classification, and 3D
  position relative to calibrated nodes. Individual identity is excluded by the
  user's explicit scope choice.
- Follow the [originality requirements](originality.md): design the application and
  experiments here; vendor API references and standard SDKs do not supply copied
  application firmware, inference code, UI, datasets, or performance claims.
- CSI is a mixed channel response, not five-inch spatial pixels. Independent
  vertical ground truth is required; class-based height guesses do not establish 3D.
- Keep real captures, participant labels, board backups, credentials, and machine
  inventories local. Commit only synthetic fixtures and non-sensitive documentation.
- Opening serial can reset hardware. Check device ownership and preserve private
  recovery artifacts before replacing firmware. Keep operator-paused services
  paused. Managed bench changes use `declarative-config` and its NixOS/GitOps flow.
- USB-over-LAN supports device access and recovery. Receiver placement supplies RF
  diversity; multiple ordinary ESP32s are not a phase-coherent antenna array.
- Prioritize people detection and controlled empty-versus-person trials. The
  [smallest-object study](../research/detectability.md) and pet-envelope work are
  deferred by the latest user steering. All four hosts have produced real CSI with original
  firmware; [short acquisition results](../remote-usb.md#verified-four-board-acquisition)
  retain drops and rejected records. Placement coordinates and independent timed
  empty/person labels are still required; an unlabeled room is not an empty baseline.
  Compare original analysis approaches and retain failed attempts while the operator
  is unavailable. Isolated body-movement sensitivity and body-part localization are
  different future measurements, with no established resolution.

- Operator labels (`docs/console.md`) are reports with server UTC times, never
  derived from CSI. Unlabeled time is not empty. A prior statement stays a draft
  until reconfirmed and is never backdated. Export trims a declared 5-second
  margin at both ends and keeps one recording session in one split.

## Where to record new evidence

- [People-first iteration log](people-first-20261214.md): attempts, failures,
  corrected diagnoses and the remaining physical acceptance boundary.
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
