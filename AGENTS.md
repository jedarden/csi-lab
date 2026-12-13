# CSI Lab

This repository is an experiment harness for ESP32 Wi-Fi channel state information.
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
- Do not describe presence, position, orientation, or identity as working without
  measured held-out hardware evidence. Split evaluation by recording session.
- Reuse Espressif ESP-CSI and inspect Spaxel before adding firmware or localization.
- Opening serial ports can reset a board. This bootstrap does not authorize flashing,
  resetting, USB/IP attachment, or restarting paused services on bench.
- Managed bench changes belong in `declarative-config` through its NixOS/GitOps flow.
- No UI is required for the CLI. Any future UI entry point must mount Agentation.
