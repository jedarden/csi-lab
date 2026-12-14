# Originality and provenance

## Binding product decisions

The user requires an original system that works physically and is easy to deploy
and use. It must detect occupants, classify a person versus a large pet, and locate
them in 3D relative to the ESP32 nodes. Named or enrolled individual recognition is
outside this version, following the user's explicit answer on 2026-12-14 UTC.

The user's originality requirement supersedes earlier notes proposing firmware or
localization reuse from other repositories. Those proposals are retired; they are
not implementation dependencies. Existing references in Git history are historical.

## Implementation boundary

- Write the application's firmware, data handling, features, inference, calibration,
  deployment flow, and UI for these requirements. Do not fork, paste, transplant,
  translate, or use another application's source as the implementation template.
- Standard libraries, SDKs, drivers, packages, and required development tools remain
  dependencies. Record each dependency's version, license, and role; do not claim
  third-party dependency code as original work.
- Documented protocol compatibility is allowed. Existing local CSV parsing and
  synthetic fixtures remain useful original project code; compatibility does not
  require importing the firmware that emits the format.
- No external model weights, labeled datasets, UI assets, or performance figures
  may be passed off as this project's implementation or measured results.
- Design features from user tasks: connect nodes, verify acquisition, calibrate
  their positions, see occupant class/location/uncertainty, and recover failed nodes.
  Do not reproduce a competing application's feature inventory or interface.

## Research and evidence

Use the [original protocol](../research/feasibility.md). Keep a trace from each
claim to an experiment, independent ground truth, session split, source/firmware
revision, and report. Report unsuccessful and inconclusive results. Source citations
identify prior technical knowledge; they do not prove worldwide novelty of an idea.

Code review should identify any copied application material before integration.
Hardware claims require actual capture evidence and independent labels. A 3D view,
synthetic dataset, simulator, class-derived height, or successful offline scorer
cannot establish that radio measurements locate an occupant in 3D.
