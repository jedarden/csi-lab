# Original exploratory presence study

People detection is the immediate research priority. Object-size limits are deferred;
body-part distinguishability is a later question. The current module compares two
original, elementary channel-change candidates. It does **not** detect a person:
every feature report and scored window retains `person_presence: "unknown"`.
Neither candidate estimates a body part, class, count, position, or voxel.

This implementation uses Python 3.11+ standard library code designed for this project.
No other application's features, source, model, or results were used as templates.

## Feature definitions

For valid original pair index `i` in frame `t`, derive
`a[t,i] = log(1 + hypot(raw_imag[t,i], raw_real[t,i]))` directly from preserved IQ.
The normalized capture's cached `amplitude` array is not trusted as an input.
Logs use the natural logarithm; values have log-amplitude units, not meters or dB.

For each non-overlapping device-time window, let `m[i] = median_t(a[t,i])`
and `v[i] = median_t(abs(a[t,i] - m[i]))`. This is the **unscaled MAD**.
The two hypotheses are:

1. **Amplitude-profile displacement:** a changed propagation path can shift the
   median amplitude profile. An explicitly empty reference session fixes
   `r[i] = median_reference_windows(m[i])`. The scored level change is
   `median_i(abs(m[i] - r[i]))`. This can react to a sustained change that has
   little within-window variability, including a stationary occupant's arrival.
2. **Temporal variability:** changing propagation can increase within-window
   variability. The score is `median_i(v[i])`. This may react to movement while
   a window's median profile remains close to the reference. A still person can
   produce a baseline-like score; this is a known weakness, not evidence of absence.

Extraction without any empty labels also reports `amplitude_level = median_i(m[i])`
and `adjacent_level_change`: the median absolute profile difference between
**consecutive available windows of the same source/PHY group**, restricted to their
common original indices. The adjacent difference is descriptive only. It is not a
fitted empty reference, a detection score, or a substitute for the reference score.
It is null when the preceding window is missing, unavailable, or lacks enough common pairs.

Uniform gain changes can trigger either candidate. Diagnostics expose a common-mode
profile shift and the residual after subtracting that shift; temporal diagnostics
compare common-mode variability with per-frame-centered variability. They help
identify a possible confound, but cannot prove that gain or a person caused a change.
`log(1 + amplitude)` also means gain invariance is not exact, especially near zero.
No gain compensation, RSSI correction, automatic baseline adaptation, or phase
inference has been invented here.

## Input and availability contract

`extract` reads one existing capture directory's `metadata.json` and `frames.jsonl`.
It preserves its session, node, synthetic flag, capture label, source configuration,
parser counts, and SHA-256 hashes of both files. It does not open serial ports.

- Raw CSI must be nonempty, even-length signed int16 integers; booleans are invalid.
  The sample order must be `imaginary,real`. `first_word_invalid` must be boolean,
  agree with any source flag, and excludes **original pairs 0 and 1**, without
  shifting the remaining indices. A source length mismatch is rejected.
- Frame session/node/synthetic metadata must agree with the capture. Missing device
  time, malformed normalized records, invalid flags, and invalid source/PHY metadata
  produce rejection counts. Any such rejected normalized frame makes the report and
  its scored windows unavailable; it cannot quietly become a zero-valued observation.
  Upstream raw-log parser rejection counts are retained separately.
- Every source address and observed PHY configuration is isolated, including channel,
  payload length, rate, modulation, bandwidth, antenna, coding, and exported gain
  fields when present. Sparse groups are not combined to manufacture enough frames.
  Missing gain metadata remains an explicit confound.
- Defaults are 1-second disjoint windows, at least 8 frames, at least 4 nonzero pairs,
  and no internal or window-edge gap above 0.5 seconds. These are engineering input
  policies, **not validated person-detection settings**. Indices must be valid in
  every frame in the window. An all-zero pair is excluded; zero values in otherwise
  active pairs are retained. Too few nonzero/common pairs makes the window unavailable.
- Time comes from the capture's device clock. A plausible 32-bit wrap is unwrapped;
  reset, reordering, or duplicate timestamps makes the recording unavailable.
  Hosts/nodes are not synchronized by this operation.
- The window span is **first-to-last observed valid frame only**. All source/PHY
  groups share that local span, so interior outages produce explicit missing windows.
  The final partial window is retained as unavailable. Leading/trailing exposure
  outside observed frames is unknown; no whole-session or tracks/hour rate follows.
- Failed/incomplete captures are unavailable. A missing calibrated group at scoring
  contributes unavailable windows, even if other groups remain observable. Unseen
  groups, stale gaps, missing pairs, and insufficient frames never become negatives.

## Commands and calibration boundary

Read unlabeled recordings without fitting anything:

```bash
python3 -m csi_lab.presence extract data/a-capture --output data/a-features.json
```

All explicit output files use exclusive creation, refuse overwrite, and are created
with mode 0600 because source identities and operator records can be private. When
redirecting stdout yourself, set `umask 077` first. Without `--output`, extraction and scoring write JSON to stdout. Models always require a
new output path. CLI errors exit 2; usable/unavailable data states remain in JSON.

A future controlled experiment needs three separately started sessions before a
held-out comparison: empty reference, independent empty threshold calibration,
and untouched evaluation. Use one fixed node, transmitter/source, PHY, firmware,
placement and room context. `context_id` is an operator declaration that those
conditions match, not an automatically verified layout. Do not assign an empty
label based on the CSI itself. Record empty conditions independently when collecting
those sessions; an unlabeled passive capture does not qualify by default. An
unlabeled capture can be declared empty only when a genuine independent observation
record supports that declaration. An explicitly occupied/person/pet capture label
contradicts an empty declaration and is rejected.

The following are command patterns for **future actually labeled captures**, not
claims that these directories or labels currently exist:

```bash
python3 -m csi_lab.presence extract data/empty-reference --context-id room-layout-v1 --output data/reference-features.json
python3 -m csi_lab.presence extract data/empty-calibration --context-id room-layout-v1 --output data/calibration-features.json
python3 -m csi_lab.presence extract data/untouched-test --context-id room-layout-v1 --output data/test-features.json
python3 -m csi_lab.presence fit --reference data/reference-features.json --threshold-calibration data/calibration-features.json --declarations data/empty-declarations.json --model data/frozen-reference.json
python3 -m csi_lab.presence score --features data/test-features.json --model data/frozen-reference.json --output data/test-scores.json
```

The declaration file is a JSON list with exactly one matching entry for each of the
two calibration sessions. Each entry supplies `session`, the exact feature report's
`capture_sha256`, the matching `context_id`, `declared_empty: true`, and nonempty
`operator`, `recorded_at`, and `note` strings. For example, replace these placeholders
only from genuine independent collection records:

```json
[
  {"session":"empty-reference-session", "capture_sha256":"exact-reference-frames-file-sha256", "context_id":"room-layout-v1", "declared_empty":true, "operator":"collector", "recorded_at":"actual-time", "note":"independently observed empty reference"},
  {"session":"empty-calibration-session", "capture_sha256":"exact-calibration-frames-file-sha256", "context_id":"room-layout-v1", "declared_empty":true, "operator":"collector", "recorded_at":"actual-time", "note":"independently observed empty calibration"}
]
```

The reference fixes profiles and pair indices. The second session fits each
candidate's threshold as `median + 6 * unscaled_MAD + 0.02` by default, with at
least three usable windows in **each** session for a compatible group. The
multiplier, additive floor, minimum counts, reference vectors, source/PHY identity,
context, extraction policy, role/session identities, capture/metadata hashes,
declarations, and calibration-score summaries are frozen in the model JSON.
`--mad-multiplier`, `--threshold-floor`, and `--min-windows` are explicit policy
options, not automatic optimization. Scoring reports a hash of the full frozen model.

This is an empirical threshold fitted on the calibration session. In-sample
calibration exceedances are retained as diagnostics, not validation. There is
**no 1% false-positive guarantee** or any other nominal error rate. A third,
untouched empty session is required even to estimate a held-out empty exceedance
rate, with unavailable windows reported alongside its denominator. Session/day/room
variation and correlated windows limit such an estimate. A person-detection claim
also needs independently labeled occupied sessions, including still occupants and
controls, and a predeclared evaluation protocol.

Synthetic and real sessions cannot calibrate or score each other. Node, context,
feature policy and version must agree. Reference and threshold-calibration session
IDs and capture hashes must differ; scoring rejects either calibration session
or a reused calibration capture hash. These checks prevent common accidental leaks,
not malicious relabeling. Reports, declarations, models and scores are caller-supplied
local artifacts, not signed ground truth. They do not prove independent collection. Keep real artifacts and operator records
in ignored `data/`.

Calibration also gates upstream parser quality: any nonzero `malformed` count
requires that session's declaration to include `accept_upstream_malformed: true`
and a nonempty `quality_note` explaining the independently assessed condition.
Without that explicit acceptance, fitting fails. Original counts and the acceptance
are frozen in the model. This does not repair corrupt data or excuse queue loss;
newly rejected normalized frames still make extraction unavailable. Exploratory
extraction retains upstream counts without pretending they are empty labels.

Scored windows are `channel-change`, `baseline-like`, or `unavailable`, with
separate candidate scores/thresholds and `person_presence: "unknown"`. The aggregate
`group_window_denominator` counts the union of observed and calibrated groups,
including absent calibrated groups. It is a grouped processing-opportunity count,
not elapsed room exposure or person-detection accuracy. No candidate emits an empty
room, a person prediction, a product pass/fail, or coordinates.

## First unlabeled exploration: 2026-12-14

The four existing original-firmware recordings were processed without declaring
empty conditions, fitting reference profiles, fitting thresholds, or scoring presence.
They come from different rooms, sources and times and are not a synchronized array.
Bench uses filtered v0.1.1; the other three use v0.1.2. These are capture descriptions,
not measured sensing accuracy or evidence that one board detects people better.

Private feature reports and the aggregation are at
`data/presence-exploration-20261214-cuvii_2q/`:
`bench-v011-filtered-features.json`, `lenovo-v012-features.json`,
`minisforum-v012-features.json`, `pi-v012-features.json`, and `summary.json`.
A fifth follow-up report, `pi-v013-features.json`, covers the separate unlabeled
v0.1.3 regression capture at `data/hardware/pi-esp32-v0.1.3-20261214/capture-60s`;
it is included in the same private summary without fitting a reference.
Source MACs and real raw traces stay in ignored files. With the default window policy:

| Recording | Frames | Source/PHY groups | Usable / all group windows | Adjacent change p50 (n) | Temporal MAD p50 (n) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bench filtered v0.1.1 | 1,232 | 10 | 31 / 630 | 0.05423 (22) | 0.06649 (31) |
| Lenovo v0.1.2 | 1,966 | 27 | 75 / 2,673 | 0.02292 (63) | 0.04782 (75) |
| Minisforum v0.1.2 | 866 | 19 | 21 / 589 | 0.03228 (9) | 0.08732 (21) |
| Pi v0.1.2 | 1,441 | 37 | 75 / 1,110 | 0.03013 (56) | 0.06954 (75) |
| Pi v0.1.3 follow-up | 1,899 | 35 | 102 / 2,065 | 0.04241 (70) | 0.06536 (102) |

Values pool descriptive windows from heterogeneous groups for a compact inventory;
use the per-group artifacts for actual within-link investigation. No comparison
above estimates occupancy or a noise floor. Minisforum and Pi required exclusion of
the invalid leading two pairs in every accepted frame (1,732 and 2,882 pair
exclusions respectively); Bench and Lenovo required none. No normalized frame was
rejected by this extraction, though original raw-log parser rejection counts remain
visible and acquisition queue/drop concerns are not solved by these features.
The v0.1.3 follow-up additionally excluded 3,798 invalid leading pairs; its observed
frame span is 58.35 seconds. It had 1,916 insufficient-frame group windows, 12 sparse
windows and 35 final partial windows. The separate acquisition report found substantial
queue loss despite no watchdog reset; this extraction neither repairs that loss nor
turns the capture into reliable person evidence.

Observed limitations and failed approaches are explicit:

- Pooling all traffic would hide source/PHY changes. Keeping groups separate leaves
  many windows unusable: insufficient frames account for 566, 2,554, 535 and 985
  group windows respectively; sparse/stale gaps add 23, 17, 14 and 13. Every group's
  final partial window remains unavailable. Passive traffic is not a stable controlled
  measurement stream, even when total frame count looks healthy.
- No empty-reference score can honestly be computed from these unlabeled recordings.
  The table reports adjacent changes only; substituting the quietest interval as
  "empty" would leak an assumption into calibration and was not done.
- The temporal candidate produces measurable variation, but motion, people, fan
  movement, radio traffic and gain are not annotated. Explaining that variation as
  human activity would be unsupported. Static versus moving people cannot yet be
  compared on these inputs.
- Synthetic tests deliberately show a uniform amplitude gain shift triggering the
  level candidate, and alternating common-mode gain triggering the temporal
  candidate. Centered diagnostics can stay zero while those scores rise. Thus
  neither approach is specific to a person, even with perfectly working code.

The next informative collection is a controlled, independently labeled empty /
walking-person / still-person series with complete session separation, consistent
source/PHY traffic, recorded gain/firmware/context and nonhuman motion controls.
Freeze reference/threshold roles before testing. Compare both candidates and their
failures on the same held-out sessions, with missing/stale windows retained.
Only after reliable people detection should body-part distinguishability be studied;
a positive channel-change score does not resolve a head, hand, limb or spatial voxel.

## Verification

`python3 -m unittest discover -s tests -p test_presence.py -v` checks raw-IQ and
invalid-index handling, source/PHY isolation, missing and stale windows, timestamp
wrap/reset, gain confounding, empty-declaration provenance, synthetic/real and
session leakage, distinct candidate responses, frozen-model behavior, and the
standalone CLI, mode-0600 output, nonfinite/malformed artifacts, and the explicit
upstream parser-quality gate. Fixtures are synthetic software tests, not physical
accuracy results. The final integrated `python3 -m unittest discover -s tests -v`
passed 67 tests on codinghome and Bench, including acquisition-transport, deadline,
EOF-cleanup and explicit UART reset regressions. This is software verification,
not physical people-detection accuracy.
