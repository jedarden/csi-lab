# CSI Lab

This repository develops an original ESP32 Wi-Fi CSI system to detect people and
large pets, classify them, and locate them in 3D relative to calibrated nodes.
Forgejo is authoritative; GitHub is a server-side public mirror. Work on `main`.

- Use `bead` (bead-rs); inspect `.beads/config.json` and checkpoint before mutations.
  Every change belongs to an owning bead; delegated work uses that owner without
  claiming it again.
- Read `docs/plan/plan.md` for application scope, implementation state, and phase
  acceptance. Keep decisions in `docs/notes/` and external sources in `docs/research/`.
  Preserve the existing operational guide paths and link them from the plan/indexes.
- Python 3.11+ standard library is the core. Keep serial access an optional dependency.
- Required verification: `python3 -m unittest discover -s tests -v` and the README
  synthetic capture/summary quickstart. Explicitly label synthetic data.
- Store real serial logs, captures, participant labels, and machine inventories in
  ignored `data/` or task-specific scratch directories. Commit only synthetic fixtures.
- Preserve raw CSI values and source metadata. Honor `first_word_invalid`, preserve
  Imaginary/Real order, and report malformed data rather than silently accepting it.
- Do not describe detection, person/pet classification, or 3D position as working without
  measured held-out hardware evidence. Split evaluation by recording session.
- Design features, firmware, algorithms, UI, and experiments for this project. Do not
  copy, fork, transplant, or inspect other repositories as implementation templates.
  Standard SDKs and dependencies are permitted; cite vendor API documentation and
  primary research as references. Own measurements establish performance.
- Detecting and classifying people versus large pets is in scope. Recognizing named
  individuals is excluded. Treat uncertain class/location as unknown.
- CSI is an aggregate radio-channel measurement. A 2.4 GHz wavelength of about 12.5 cm
  does not create 12.5 cm voxels. Prove vertical localization with independent ground
  truth; a class-based height guess or rendered point cloud is not that evidence.
- Opening serial ports can reset a board. Verify port ownership, identify the board,
  and preserve private recovery artifacts before replacing existing firmware. Avoid
  device-wide changes when a narrower operation suffices. Keep operator-paused
  services paused; their restart is not a prerequisite for this independent system.
- Managed bench changes belong in `declarative-config` through its NixOS/GitOps flow.
- The product needs guided deployment, node calibration, health diagnostics, and an
  understandable 3D view with uncertainty/stale states. That product UI does not
  exist yet; `csi_lab/console.py` is a channel-trace and operator-labeling console
  (`docs/console.md`). Every UI entry point must mount Agentation and verify
  agentation-root; after UI changes run `tests/ui/check_console.mjs`.
  The page header shows the version so the operator can quote it. Bump the semver
  in `pyproject.toml` and `csi_lab/__init__.py` with every console change.
- Operator labels are ground truth records. Only an explicit operator action may
  create, extend or end one, and `empty` needs explicit confirmation.
