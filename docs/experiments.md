# Person and large-pet 3D experiment protocol

The product target is detection, person-versus-large-pet classification, and 3D
location relative to calibrated nodes. Individual identity and orientation are not
release requirements. The [application plan](plan/plan.md) defines draft performance
and usability targets; the [original research protocol](research/feasibility.md)
records our hypotheses, controls, and no-go decisions.

The latest priority is [people detection first](people-trials.md). Pet-envelope,
small-object and 3D acceptance remain later work; current unattended captures are
unlabeled. The people-first protocol defines reference, validation, moving/still
person trials and confounder controls before any accuracy claim.

## Record enough context

Each recording needs a unique session ID, pseudonymous subject/pet token where
relevant, occupied/empty and class labels, independently measured position, a
consistent physical track-point definition, and label uncertainty. Record node
antenna coordinates/heights/orientations, radio configuration, firmware/SDK/source
hashes, source packet rate, room conditions and changes, timestamp alignment/error,
and the train/validation/test assignment. Keep real data in ignored local storage.

Use one declared coordinate frame in meters and record transforms to each node.
Each receiver has its own boot ID and clock. Host arrival times do not establish
phase coherence or simultaneous RF alignment. Five-inch radio wavelength does not
supply five-inch body voxels. Ground truth must come from an independent physical
reference, not the CSI model, class label, or a chosen display height.

## Pilot sequence

1. **Acquisition.** Establish the board, preserve recovery artifacts, build original
   firmware, and capture a controlled source. Examine raw retention, malformed rows,
   channel/PHY groups, sequence gaps and device timing before model fitting.
2. **Presence.** Repeat empty-room and occupied blocks, including still occupants
   and ordinary object-motion controls, across independently started sessions.
   Report unknown availability as well as false positives and misses.
3. **Spatial information.** Compare same-x/y, different-z positions with independent
   truth, and independent x/y changes at similar z. Use multiple measured receiver
   locations/heights. Compare fixed-height and class-height controls; neither can
   count as an RF measurement of height. Hold out sessions and marked positions.
4. **Classification.** Record different people and declared large-pet types/sizes.
   Include crouching/sitting people and naturally overlapping body-height conditions.
   Hold out people/pets and days. Report class confusion and unknowns independently
   of location error so a height shortcut cannot stand in for discrimination.
5. **Fusion and recovery.** Compare one-link and multi-link inference on the same
   held-out sessions. Repeat direct USB versus remote transport and link-interruption
   tests. Show unavailable or stale position explicitly rather than carrying it
   forward as a fresh observation.
6. **Product use.** Once sensing gates pass, observe non-experts installing, enrolling,
   calibrating, validating and recovering the system. Record intervention counts and
   time to a correctly interpreted class/location/uncertainty display.

## Evaluation and evidence rules

- Freeze targets and final test splits before tuning. Split whole sessions before
  generating overlapping windows; fit preprocessing only on training sessions.
- Keep an untouched final test set of sessions, positions and subjects/pets. Report
  each population and session count and the physical conditions to which results apply.
- Preserve all truth opportunities in detection/classification/coverage denominators.
  Report conditional position errors with location coverage, not as a standalone score.
- Report Euclidean 3D and separate x/y/z absolute errors, especially vertical error.
  Compare measured z against fixed-height and class-height controls on held-out data.
- Bootstrap uncertainty by session, with subgroup reports for class, still/moving,
  crouching, overlap, room changes and failed input streams. Do not treat adjacent
  frames as independent physical trials.
- Record unsuccessful and inconclusive trials and explicit no-go results. A better
  plot or a changed threshold after seeing test data does not turn a failed gate green.

The original [offline scorer](evaluation.md) can evaluate caller-supplied single
class/coordinate opportunities and count missing/stale estimates. It does not
establish acquisition, physical provenance, independent labels, frozen splits,
multitrack association or confidence calibration. No product sensing accuracy has
been established by the synthetic examples.
