# CSI Lab occupant sensing product plan

> An original local product that detects occupants, distinguishes people from large pets,
> and estimates their measured three-dimensional position relative to calibrated ESP32 nodes.

**Type:** Greenfield
**Status:** Draft product specification; physical feasibility and product implementation unverified
**Last updated:** 2026-12-14
**Outcome owner:** `csi-dd30bfa2`; this document is the single canonical application plan.

## 1. Mission & North Star

**North Star:** A non-expert can install the system in a room and see reliable occupant
presence, person/large-pet/unknown classification, and an honest live x/y/z location with uncertainty.

**Overview:** The product serves a local room operator through guided setup and a local UI.
The repository has original Python CSV ingestion/quality diagnostics (11 baseline tests), an
original offline truth-versus-prediction scorer and tests, and operational documentation. The
original passive acquisition firmware has compiled, loaded, and captured real CSI; its first
transport trial exposed queue loss that requires improvement. No validated people detector, calibrated
network, real 3D result, 3D product UI or product deployment exists. A narrow
[live console](../console.md) shows per-node channel traces and capture quality and
records operator-reported room labels with audit history and margin-trimmed export
(owned by `csi-5fa98548`). It makes no presence decision.
Completion of this plan does not mean completion of that product or successful hardware testing.

Original exploratory [channel-change analysis](../presence.md) now implements two
transparent candidates, explicit-empty reference/threshold fitting and separate-session
scoring. Every result retains unknown person presence; no real empty declarations or
person-detection model have been fitted. The [SSH capture controller](../remote-capture.md)
adds repeatable host-local acquisition with explicit subprocess and raw-byte checks.

The [four-host acquisition probes](../remote-usb.md#verified-four-board-acquisition)
now cover Bench and Lenovo ESP32-S3 boards plus Minisforum and Pi classic ESP32s.
Original flash backups, target-specific builds, verified writes and short real CSI
captures exist. Queue loss and internally rejected/truncated records remain; no
controlled object-size trial, common-source synchronized capture or calibrated
node geometry has passed. These probes do not complete Phase 0 or Phase 1.

**Current priority:** the user now requests people detection first and has deferred
the separate [smallest-object study](../research/detectability.md), owned by
`csi-d14fc094`, along with pet-envelope work. Begin with labeled empty-versus-person
room trials. Later sensitivity to isolated body movement must be distinguished from
locating distinct body parts; neither is established. Four receivers are available
in different rooms, which currently supply separate deployment/sensitivity probes.
One receiver plus a source can begin presence trials. Receiver count and mounting
height do not establish calibrated 3D sensing.

Existing commands and their limits are in [capture](../capture.md); host and remote-device
context is in [bench](../bench.md) and [remote USB](../remote-usb.md). [Notes](../notes/README.md)
and [research](../research/README.md) record decisions and source constraints. This plan
supersedes the former orientation/identity roadmap. Hardware actions need their actual
execution authority: this documentation assignment opens no ports and flashes no boards.

## 2. Non-Goals (Explicit Scope Boundaries)

- **Individual identity is excluded.** The user explicitly excluded recognizing named people;
  temporary track IDs only associate observations within a session.
- **Skeletons, pose, orientation products, and through-wall coverage are excluded.** They add
  distinct inference problems beyond reliable occupant class and measured position in one room.
- **Camera or extra-sensor deployment is excluded.** Product inference uses ESP32 Wi-Fi links;
  temporary independent laboratory ground truth is measurement equipment, not a deployed input.
- **Copying another project is forbidden.** No inspection/transplant of Spaxel or another
  application's firmware, models, UI, features, or experiment results; no simulator accuracy claims.
  Standard vendor SDK/API documentation is allowed. All application code and experiments are original.
- **Whole-home scale and unlimited simultaneous occupants are held.** First release supports a
  declared single-room envelope and up to two occupants, including one person plus one large pet;
  larger capacity requires a separately approved outcome after Phase 5 acceptance.

## 3. Hard Requirements (Non-Negotiable)

- The system **MUST** detect presence and classify `person`, `large_pet`, or `unknown`, including
  still occupants; uncertainty **MUST NOT** silently become an empty-room assertion.
- Valid position **MUST** contain independently measured x, y, and z in meters in one calibrated
  frame. Unobserved, stale, or unsupported axes **MUST** be null with a reason; no assumed floor
  z, class-to-height lookup, or 2D result labeled 3D is allowed.
- The product **MUST** use original application firmware atop a pinned compatible ESP-IDF SDK,
  original processing/models/UI, and its own real experiments. Existing local CSV parser
  compatibility remains an import facility, not permission to reuse firmware.
- The system **MUST** preserve raw CSI and provenance, honor invalid samples, distinguish synthetic
  from real data, and split evaluation by sessions before windowing.
- The UI **MUST** support flashing guidance, node placement/calibration, health, uncertainty,
  and recovery; every UI entry point **MUST** mount Agentation and verify its root after load.
- Failed RF 3D observability **MUST** stop the 3D release; software completeness cannot waive it.
- No automatic purchases, hardware resets, flashing, USB/IP attachment, or managed service changes
  follow from a roadmap entry. GitOps and repository operating rules remain binding.

### 3.1 Normative Language

Capitalized MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY follow RFC 2119 normative language.
Draft numerical goals below become frozen acceptance thresholds before collection, never
post-hoc claims that existing hardware has achieved them.

## 4. Glossary

- **Occupant:** a person or a large pet within the declared room envelope. The pilot candidate
  is dogs of at least 15 kg, an engineering assumption to resolve in OQ4 rather than a user-given
  species restriction. Freeze the tested species/size envelope before collection and treat
  unsupported animals as unknown until separately validated.
- **Track point:** the geometric center of an independently annotated occupied-body 3D bounding
  box, including torso/head/limbs but excluding tail, leash, and loose carried objects; use the
  same annotation manual for people and pets and report inter-annotator disagreement.
- **Room frame:** right-handed meters; origin is a marked floor corner, x follows the marked wall,
  y extends into the room, z points upward. Node antenna-center positions share this frame.
- **Measured 3D:** RF-derived position validated against independent physical ground truth;
  predictive inference is allowed, but a prior or class label alone is not a z observation.
- **CSI/link:** complex channel response across reported frequency samples for one transmitter
  and receiver, mixing propagation paths; not a point cloud or direct body reflection image.
- **Session:** one independently started recording with documented layout, firmware, conditions,
  and labels; session/day/subject/pet separation is stronger than adjacent-window separation.
- **Unknown/degraded:** respectively insufficient class evidence or inadequate input/position
  validity. Absence, unknown class, and unavailable position are separate output states.

## 5. Acceptance Scenarios

All target values are proposed product goals, not validated results; §12 defines denominators.

### Scenario 1: Install and observe an occupant

- **Setup:** supported clean host, versioned release kit, calibrated test room up to 5 × 5 × 3 m,
  validated layout and one unseen person or large pet; no development tools assumed for operator.
- **Action:** operator follows UI onboarding, records node coordinates, runs guided validation,
  then occupant follows a held-out route with stops and height changes.
- **Expected:** presence, class, timestamped x/y/z and uncertainty appear with visible node health.
- **Pass:** installation/usability and detection/class/xyz/latency goals in §12 pass together;
  node geometry and calibration identity are visible; still occupancy remains evaluated.
- **Fail:** polished display with failed physical metrics, invented z, or hidden invalid inputs.

### Scenario 2: Person versus pet and simultaneous occupancy

- **Setup:** unseen people/pets in separate held-out sessions, with crouching people and large
  pets at overlapping body-center heights; include empty room, moving fan and carried-object controls.
- **Action:** run randomized single and person-plus-pet trials, including crossings and occlusion.
- **Expected:** two temporary tracks where supported; ambiguous observations return unknown.
- **Pass:** §12 class/count/continuity gates pass by condition; crouching-person results are reported
  separately, and unknown rate is bounded so abstention cannot conceal classifier failure.
- **Fail:** pet inferred from low z alone, merged occupants reported as correct, or identity implied.

### Scenario 3: Degraded stream and recovery

- **Setup:** validated live session; one receiver disconnects, resets, or changes radio configuration.
- **Action:** interrupt input for 3 seconds, restore it, then repeat with a physically moved node.
- **Expected:** affected positions become unavailable within 1 second; UI explains the failed link.
  Restored streams warm up for 5 seconds; moved nodes require explicit recalibration.
- **Pass:** stale z is null, outages count in availability metrics, track gaps are recorded; no
  silent baseline adaptation hides movement or occupancy; approved recovery restores honest health.
- **Fail:** extrapolated stale position presented as measured, reused calibration after node move,
  or automatic reset/flash as a hidden recovery action.

## 6. Architecture

### 6.1 Component Overview — Components

| Component | Responsibility and state |
| --- | --- |
| `csi_lab/cli.py`, `parser.py`, `quality.py` | Existing local import/capture/diagnostics; optional serial path unverified physically |
| `firmware/` | Original passive ESP32-S3 receiver prototype; first real capture works but reports queue loss. Controlled transmitter, shared packet IDs and product node lifecycle are planned |
| `csi_lab/session.py`, `alignment.py` (planned) | Multi-link coordinator, explicit clock uncertainty, quality masks and recording lifecycle |
| `csi_lab/features.py`, `inference.py` (planned) | Training-only preprocessing; presence/class and RF-derived xyz with calibrated uncertainty |
| `csi_lab/tracking.py` (planned) | Gated association and short-lived track IDs; separate predicted and observed state |
| `csi_lab/evaluate.py` | Original offline supplied-label scorer exists; physical acquisition, frozen splits and release gates remain planned |
| `csi_lab/console.py`, `capture_control.py`, `live.py`, `labels.py`, `export.py`, `web/` | Implemented: capture supervision, descriptive live traces, append-only operator labels, labeled-slice export, replay and browser UI |
| `csi_lab/server.py`, `ui/` (planned) | Product onboarding, geometry, occupant state, uncertainty, 3D view and artifact versions |

### 6.2 Data Flow

Original transmitter sends sequenced Wi-Fi traffic → spatially separated receivers capture
CSI → bounded firmware buffers export timestamped/versioned records → host records raw bytes
and groups compatible links → aligns by shared packet sequence with bounded clock-fit error →
quality-masked features → presence/class plus xyz distribution → association → UI/API.
Independent labels enter evaluation only, never production features or runtime inference.
A representative occupant update carries frame IDs, calibration/model versions and age through
all layers, so the UI can invalidate it rather than continue displaying a stale dot.

### 6.3 Concurrency / Execution Model

One acquisition worker owns each serial device; one session coordinator owns alignment and
one writer per capture directory. Bounded queues drop derived work before blocking raw capture
and record overflows; sustained overflow invalidates live inference. A separate inference worker
consumes aligned 1-second rolling windows at a draft 10 Hz update rate. The API only reads
immutable latest snapshots. No neural-network work or serialization occurs inside Wi-Fi callbacks.

### 6.4 Technology Decisions (Why X Over Y)

- **Original ESP-IDF apps:** use the vendor's supported CSI callback/configuration APIs after
  target verification, rather than transplanting sample applications or other repositories.
  Pin target/SDK/toolchain and record every application build. See the standard
  [ESP-IDF Wi-Fi driver guide](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/wifi-driver/index.html).
- **Measured spatial diversity:** begin comparisons with a common transmitter and three receivers
  on distinct room paths and different mounting heights; compare a fourth when available.
  The user reports four boards connected across bench, Minisforum, Lenovo and Pi. These are
  experimental layouts, not sufficient-node formulas or a reason to require another purchase.
- **Empirical RF inference:** begin with windowed amplitude changes, temporal spectra and
  per-link normalization, comparing regularized class/regression baselines before larger models.
  Independent single-antenna ESP32s are not a phase-coherent array and do not provide true AoA
  or time-of-flight. At 2.4 GHz wavelength is about 0.125 m; it establishes no five-inch voxel resolution.
- **Python host and local browser:** extend the original standard-library capture core; keep
  any numerical inference packages isolated in pinned optional extras. Begin with regularized
  baselines to diagnose observability before accepting opaque learned models. Browser UI provides
  installation/health accessibility; offline CLI remains the inspectable machine surface.

## 7. Data Model — Data Models

### 7.1 Core Entities

| Entity | Fields/types and constraints |
| --- | --- |
| Existing capture | `raw.log` bytes; `frames.jsonl` schema v1 with source strings, signed-int16 exported I/Q, device/host times, session/node/label/synthetic; `metadata.json` status/counts/errors |
| Existing exploratory features/reference | schema v1 device-time windows; original valid pair indices; source/PHY identity; log-amplitude medians/MADs; unknown person presence; explicit unavailable states; declared-empty calibration/session/context/artifact hashes; frozen empirical thresholds, not accuracy guarantees |
| `Installation` (planned) | schema/version/id strings; frame origin/axes; room bounds float[3]; nodes `{id,role,antenna_xyz_m:float[3],orientation,uncertainty_m,firmware_hash}`; radio config; calibration hash |
| `Session` (planned) | UUID, install hash, UTC start, monotonic origin, boot IDs, code/SDK/model versions, transport, expected sequences, conditions, private label path, split assignment |
| `LinkFrame` (planned) | tx/rx/boot IDs, sequence uint32, rx time, PHY config, invalid mask, raw samples, gain policy, host time, alignment error; export schema version distinct from existing CSV |
| `TruthLabel` (planned) | timestamp/uncertainty, anonymous subject token, class, box corners float[6], derived track point, annotation confidence/method; never inferred from CSI/class |
| `TrackState` (planned) | session-scoped UUID, presence/count, class probabilities, observed xyz float[3] or null axes, covariance 3×3, validity reasons, frame age, predicted flag, provenance hashes |
| `EvaluationReport` (planned) | frozen protocol/split and artifact hashes; counts, subgroup metrics, session-bootstrap intervals, abstention/outages, pass/fail for each gate |

### 7.2 Source of Truth & Storage

Raw sessions plus independent labels and versioned manifests are authoritative;
quality/features/models/reports are derived and regenerable. Current prototype manifests
record hashes and declarations, not signed physical provenance; release signing remains
planned. Existing CSV keeps original sample
order and first-word flags; amplitude pair indices are not yet physical subcarrier maps.
Real captures, identities, ground truth, device inventories and firmware backups remain ignored
under `data/`; only synthetic fixtures and aggregate non-sensitive reports enter Git.
New manifest schemas are additive/versioned; incompatible versions fail closed. Default real-data
retention is 30 days after evaluation, then explicit deletion; calibration/model manifests remain
until installation removal. Operator can export/delete local records; no cloud upload is required.

## 8. Pre-Flight Safety

### 8.1 Edge Case Catalog

- **EC-01: Reset/wrap/reordering.** Retain raw data; new boot ID opens an epoch. Plausible timestamp
  wraps are unwrapped only within that epoch; ambiguity invalidates alignment and position.
- **EC-02: Channel/PHY/sample format change.** Split quality groups, reject incompatible feature
  input and report `radio_config_changed`; never reinterpret indices with an old model.
- **EC-03: Node moved/calibration missing.** Explicit UI confirmation or persistent link-baseline
  shift enters `calibration_required`; positions are unavailable until guided verification.
- **EC-04: No vertical evidence/overlapping occupants.** Return null z or unresolved count/class;
  a tracker prediction may be shown distinctly for at most 0.5 seconds, never scored as observation.
- **EC-05: Saturation/invalid samples/empty CSI.** Preserve samples; honor invalid mask and reject
  windows below declared usable link/sequence thresholds; prevent interpolation over >100 ms gaps.
- **EC-06: Output exists/disk full.** Existing capture refusal stays exit 2 with no overwrite;
  disk-full stops capture, marks incomplete, disables inference and retains readable artifacts.

### 8.2 Failure Modes & Recovery

| Failure | Detection | Recovery | Data safety |
| --- | --- | --- | --- |
| Receiver/USB/IP outage | missing sequence/heartbeats, >1 s age | indicate degraded; operator restores transport; 5 s warmup | preserve partial logs and mark unavailable interval |
| RF/environment drift | quality shift plus failed guided reference checks | repeat empty-room and marked-position validation | retain prior calibration; no occupied baseline overwrite |
| Bad firmware/model | hash/schema mismatch or failed smoke test | explicit restore previous compatible release | preserve board backup and versioned manifests |
| Host crash/overflow | incomplete status, queue counters | new session; review last raw chunk and health | never append into or relabel completed session |

### 8.3 Invariants (Must Always Hold)

No valid measured point without compatible calibration, fresh inputs and validated axes; no
synthetic/ground-truth feature leakage; no test-session preprocessing fit; no class-derived z;
no zero-error claim from dropped detections; no hardware action hidden inside a read-only check.

### 8.4 Rollback

Release bundles retain previous host package, original firmware binaries, model, install manifest
and matching schema hashes. Before an authorized flash, preserve recoverable board contents and
configuration when feasible; if recovery cannot be assured, stop at that decision. Revert the
whole compatible bundle, restart into degraded state, then run reference validation. Do not
rollback by overwriting raw sessions or claiming calibration remains valid after hardware changes.

## 9. Phasing — Implementation Phases

Every phase is pending. Completion criteria must pass on the same recorded commit and artifact
set; plan scoring/unit tests cannot satisfy physical gates. Resolve each named question by its
phase boundary. Later implementation is admitted through the owning outcome, not by this roadmap.

### Phase 0: Walking Skeleton — real RF and vertical observability gate

**Goal:** exercise the riskiest real dependency: whether available ESP32 RF links encode useful
independent vertical position across sessions. Time box: 10 authorized working days, including
at most two documented layout revisions; unavailable hardware produces a blocked result, not a pass.
**Delivers:** original minimal firmware, direct-USB acquisition, coordinate calibration, independent
truth, simple held-out xyz baseline, and a throwaway local UI showing xyz validity/uncertainty.
**Real dependency exercised:** actual provisioned radios and a measured test volume; repeatable
on demand in the named Occupant Reference Room oracle (§10.3), without a production event.
**Exit criteria:** planned `python3 -m csi_lab phase0 --manifest data/reference/manifest.json`
performs capture→alignment→baseline→held-out report→local viewer; requires available authorized
hardware and independent labels, and is not implemented today. Capture ≥30 min with ≥99% valid
candidate records and ≥90% scheduled packet observations per link (sequence-based, not log gaps).
At fixed x/y, randomize at least three independently measured body-center z ranges separated
by ≥0.4 m, using human posture and safe ordinary pet behavior, never a class-to-height label.
Across ≥6 sessions on ≥3 days, hold out whole sessions and positions. Require z MAE ≤0.30 m,
≥25% lower than training-only constant-z and x/y-only baselines, with session-bootstrap 95%
interval for improvement above zero; also require full xyz p90 ≤1.0 m and usable output ≥90%.
Compare multilevel layout with same-height and single-link ablations; report null/negative results.
**Does NOT include:** production classifier, two-occupant release, full onboarding or reliable
3D claims beyond this measured volume. Failure/inconclusive at budget end stops downstream
3D work and triggers §15 Plan B; Phase 0 is not complete until the real dependency is exercised.

### Phase 1: Reliable acquisition and calibrated installation

**Delivers:** original versioned firmware/export protocol, stable IDs, bounded host pipeline,
geometry wizard, clock/alignment error report, and health view. Compare 30-minute direct USB
baseline against USB/IP on identical radio settings before selecting remote device access.
**Completion criteria:** recovery/invalid-input integration tests and Scenario 3 pass; fresh
installation reproduces signed artifact hashes; packet observation and jitter differences are
reported, and transport induces ≤2 percentage-point usable-window loss. Unknown synchronization
or unavailable remote host blocks remote claims without blocking the verified direct-USB path.
**Does NOT include:** classifier/localization acceptance, owned by Phases 2–3.

### Phase 2: Presence and person/pet/unknown

**Delivers:** predeclared labeled protocol, original baselines, calibrated class probabilities,
empty/object controls and guided optional per-room data collection with explicit operator consent.
**Completion criteria:** Scenario 2 single-occupant portion meets detection/class goals (§12) on
untouched sessions including unseen people and pets, crouching/height-overlap and stillness;
compare majority, motion-only, height-only and shuffled-label controls. Freeze class thresholds
on validation sessions and record inference cost on the declared host.
**Does NOT include:** accepting 3D accuracy or two-occupant continuity, owned by Phases 3–4.

### Phase 3: True xyz localization and uncertainty

**Delivers:** original multi-link estimator using calibrated geometry and measured RF features,
independent xyz labels, confidence calibration and explicit unavailable-axis behavior.
**Completion criteria:** §12 xyz/vertical/availability/uncertainty goals on unseen positions,
subjects/pets, days and post-restart sessions; frozen coordinate transforms; no class/height
shortcut; baseline/ablation comparison and movement/recalibration recovery pass.
**Does NOT include:** multi-occupant association and release installation usability.

### Phase 4: Two occupants and complete product UI

**Delivers:** up-to-two-track association, guided install/flash/calibration, 3D room and axis views,
uncertainty ellipsoids, accessible status, local export/delete, recovery and release packaging.
**Completion criteria:** all three scenarios meet §12 for one person plus one pet and two people;
count errors/merges/ID switches are included. Five non-expert testers complete onboarding tasks;
each UI entry point verifies `!!document.getElementById('agentation-root')` after loading.
**Does NOT include:** additional rooms, identities or unsupported species.

### Phase 5: Repeated physical acceptance and delivery

**Delivers:** clean-install release bundle, limitations card, calibration/health guide, repeatable
real-data evaluation and held-out commissioning check for each deployed installation.
**Completion criteria:** frozen protocol passes all scenarios and §12 gates on untouched final
sessions; 8-hour local soak and restart recovery pass; installation after reboot works without
a developer; report actual host/hardware, failed trials and confidence intervals. Ship only the
validated envelope; room transfer outside it is explicitly unsupported until measured.
**Does NOT include:** additional speculative capabilities. Product completion requires this gate.

## 10. Testing Strategy & Quality Gates

### 10.1 Test Levels

Unit tests protect parser/geometry/transforms, validity and association invariants. Integration
checks cover original firmware schema/sequence resets, serial/USB/IP and replay alignment.
End-to-end tests implement §5 and benchmark inference against independent truth, including
no-person/object motion, still occupants, crouching people, large pets, crossings and link loss.
Collection starts with ≥6 independently started sessions across ≥3 days for Phase 0; release
uses ≥12 sessions across ≥4 days, ≥4 people and ≥3 large pets, with ≥1 person and ≥1 pet held
out entirely. This is a minimum pilot population, not population-wide proof; expand if session
confidence intervals cannot resolve the gates. Randomize paths/conditions; keep truth annotation
blind to predictions; repeat calibration and assess annotation error (target ≤0.10 m).

Hypotheses: spatial/height diversity lowers held-out vertical error; RF features separate person
from pet beyond height; uncertainty predicts actual error; host-local SSH transport preserves
usable acquisition. USB/IP remains an optional transport requiring separate acceptance.
For each, preregister controls, effect size, session-bootstrap interval and pass/fail decision.
No tuning on final test sessions; report unseen-subject and crouch subgroups separately.

### 10.2 Quality Gates (Stop-Ship)

Physical Phase 0 must pass; all §12 metrics and scenario conditions must pass together with
coverage/abstention reported. Test leakage, missing independent labels, unavailable z, unknown
firmware provenance, failed recovery or synthetic-only results are stop-ship failures. Freeze
model/protocol before final trials; failed gates reopen the responsible phase rather than
changing labels/thresholds after seeing results.

### 10.3 Test Oracle Access

**Oracle:** Occupant Reference Room, a nonproduction marked volume with measured node coordinates
and independently annotated body boxes from consenting observer measurements or separately approved
temporary measurement equipment. Specify timing alignment/error first; no deployed extra sensor.
**Available scoring command:** `python3 -m csi_lab evaluate --truth data/reference/truth.jsonl
--predictions data/reference/predictions.jsonl`. It joins exact `(session,sample_id)` keys, includes
missing/stale outputs in denominators, and reports conditional Euclidean/per-axis errors plus
occupied-location coverage. Supplied `synthetic:false` is only declared hardware, never verified
physical provenance. It currently scores empty/person/large-pet labels with unknown predictions;
unknown truth, multiple tracks, confidence, latency and independent split checks require extensions
before their release gates. The scorer does not infer position from CSI or prove independence.
**Planned full oracle:** `python3 -m csi_lab replay --manifest data/reference/manifest.json --split test`
will rerun inference from raw sessions and feed independent withheld truth to the scorer; `phase0`
will additionally acquire fresh RF evidence. Replay/capture orchestration and truth data do not
exist today. OQ2 blocks physical acceptance; synthetic fixtures prove software plumbing only.

### 10.4 Inner-Loop Budget

**Per-change check:** `python3 -m unittest discover -s tests -v` plus README synthetic
capture/summary, bounded to 3 minutes on codinghome; use fresh scratch output directories.
This existing command does not test sensing. Add targeted replay/firmware checks with changed
components; firmware build budget ≤5 minutes after dependency cache. Full frozen hardware,
held-out-data, recovery and usability gates run per release/model/calibration change, not per
prose edit. Record actual command, host, outcome and scope; a timeout is not a pass.

## 11. Security & Threat Model

| Threat | Vector | Mitigation | Test |
| --- | --- | --- | --- |
| Room activity disclosure | logs, labels, LAN UI | local-only storage, ignored real data, loopback bind by default, explicit export; optional tailnet bind admits only listed signed-in users | inspect Git/export and reject unauthenticated non-loopback access |
| Device takeover | firmware update or USB/IP | operator-confirmed device identity; trusted management network; hash-verified bundles | wrong-board/mismatched-image refusal and interrupted-update rehearsal |
| Malformed/spoofed telemetry | serial/network inputs | schema/size/rate bounds, permitted source/boot identity, fail-degraded | fuzz lengths/sequences, unknown sender and stale replay tests |
| False confidence | synthetic or stale records promoted to live | provenance tags, age and calibration gating throughout UI/API | replay and disconnect scenarios cannot produce fresh measured state |

**Secrets:** Wi-Fi credentials come from local operator provisioning, are kept out of artifacts
and Git, and are never logged or echoed. Remote exposure requires authenticated explicit
configuration; default installation has no cloud dependency or public listening endpoint.

## 12. Performance Budgets

Draft product goals apply together within the measured ≤5 × 5 × 3 m single-room envelope,
validated node geometry and up-to-two occupants. Reference host: local Linux x86-64, ≥4 CPU
cores and 8 GiB RAM, CPU inference only; exact model/OS and radios must be recorded before tests.
These are unvalidated requirements, not ESP32 specifications or promises about arbitrary rooms.

| Metric | Budget | Reference condition / how measured |
| --- | --- | --- |
| Presence | recall ≥0.95; false occupied time ≤2% | 1 s intervals, include still ≥60 s and empty/object controls; count missing truth/prediction intervals explicitly |
| Count | exact-count accuracy ≥0.90 | empty/one/two-occupant balanced trials, merges and missed tracks fail |
| Person/pet/unknown | macro F1 ≥0.85; known-class unknown rate ≤10%; unknown recall ≥0.80 | independently labeled classes; unseen humans/pets, held-out object/unsupported-animal controls; publish confusion matrix |
| True xyz | Euclidean error p50 ≤0.50 m, p90 ≤1.0 m | independent occupied-body center, matched tracks; misses/unavailable are failures in availability, not dropped silently |
| Vertical | absolute z error p50 ≤0.20 m, p90 ≤0.40 m | same-x/y height changes, crouching/standing and pet trials, held-out positions/sessions |
| Usable position | ≥95% occupied intervals | all requested axes fresh/valid; publish class/subgroup rates and censored error CDF |
| Uncertainty | 90% xyz region coverage 85–95%; median region diameter ≤2 m | held-out truth; calibration on validation only, report coverage versus width |
| Latency/update | p95 sensor-to-render ≤1.5 s; updates ≥5 Hz | include window delay, measured device alignment and UI receipt; report timing uncertainty |
| Track continuity | IDF1 ≥0.90; ≤1 ID switch/occupant/10 min | labeled two-occupant paths, crossings and occlusions; include outage gaps |
| Resources/reliability | host RSS ≤2 GiB; 8 h no unhandled crash | release recording/inference/UI soak, bounded queues and disk budget visible |
| Installation/usability | first install ≤45 min; recalibration ≤10 min; ≥4/5 novice task success with no developer help | timed flash/place/calibrate/recover exercises; zero CLI requirement; record all failures |

Report point estimates with session-bootstrap 95% intervals; unresolved intervals crossing a
required threshold yield inconclusive, not success. Record all sessions/trials and per-condition
metrics so aggregate scores cannot hide failure on pets, vertical changes or stationary people.

## 13. Operations (Deploy, Migration, Monitoring)

### 13.1 Deployment & Configuration

Ship pinned original firmware per verified target, host wheel with isolated inference extra,
local UI assets and checksummed model/calibration schemas as one versioned bundle. Guided
onboarding selects the intended board, shows backup/recovery steps, confirms flash explicitly,
records measured node coordinates/heights/antenna direction, then runs empty and occupied
reference checks. A failed geometry/vertical validation prevents the green ready badge.
Planned non-interactive `csi-lab doctor --installation data/install.json --json` checks host,
versions and passive stream health; device-mutating operations require explicit separate flags.
Clean installs and offline restart are release checks; managed bench changes use declarative-config.

### 13.2 Migration / Backward Compatibility

N/A — greenfield product, no deployed product state to migrate. Keep existing capture CSV
import/summary artifacts unchanged; do not reinterpret historical/synthetic logs as calibrated
3D sessions. New application export and model schemas get explicit adapters/version checks.

### 13.3 Monitoring & Health

Display per-link frame age, scheduled/observed sequences, invalid samples, boot epoch,
alignment uncertainty, queue/disk state, firmware/model/calibration compatibility and coverage.
Separate capture health, class confidence and xyz validity. Planned `doctor` returns machine
reasons and actionable UI steps; no silent automatic firmware changes. Calibration drift
checks and reference validation are required after a node/furniture change or suspect baseline.

## 14. API / Interface Design

**Available today:** `python3 -m csi_lab capture --input PATH --output NEW_DIR --node ID
--label LABEL --session ID [--synthetic]`; optional serial uses `--port`, `--baud`, `--duration`.
`python3 -m csi_lab summarize DIR` emits quality JSON, not occupant estimates.
`python3 -m csi_lab evaluate --truth PATH --predictions PATH` scores supplied JSONL labels and
coordinates (§10.3), with no RF inference, provenance verification or automatic acceptance decision.
Its rows require `session`, `sample_id`, `class`, `synthetic`, and occupied `position_m:[x,y,z]`;
predictions additionally require `status:located|unknown|stale` with coherent nullable position.
Existing exits:
0 success, 2 invalid input/capture failure, 130 interrupted capture; partial artifacts retain status.

**Planned only:** `phase0 --manifest PATH`, `replay --manifest PATH --split test`,
`doctor --installation PATH --json`, and `serve --installation PATH --bind 127.0.0.1`.
Local API: `GET /v1/health`, `GET /v1/installation`, `GET /v1/tracks` return schema/version,
timestamp, validity reasons and provenance; track responses use §7 nullable axes and class
probabilities. UI offers a floor view plus explicit height/3D view, labeled units and uncertainty;
it shows unknown/out-of-coverage separately from empty and retains no identity profile.
**Planned error contract:** CLI exit 2 configuration/input error, 3 unmet quality/acceptance gate,
4 unavailable hardware/dependency; HTTP 503 for not-ready with `{code,message,retryable,details}`.
Stream health may be 200 with explicit degraded state; never a healthy-looking stale position.

## 15. Risk Register & Plan B

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R1 | ESP32 CSI lacks separable vertical/body-center information | high | product-blocking | real multilevel held-out Phase 0 gate before model/UI expansion |
| R2 | Person/pet model learns height, subject or room shortcut | high | wrong class | crouch/pet height overlap, unseen subjects/pets, ablations and unknown controls |
| R3 | Multipath/room changes invalidate calibration | high | unsafe confidence | bounded installation envelope, repeat sessions, drift/validation and null outputs |
| R4 | Two occupants cannot be resolved | high | release capacity failure | count/association trials and measured limit; no concealment through merged tracks |
| R5 | Device target/recovery/USB/IP unavailable | medium | blocked collection | passive inventory first; explicit authority; direct USB baseline; preserve recovery |
| R6 | Ground truth noisy or leaks into training | medium | false accuracy | independent blind annotation, timing/error audit, split manifests and fixed test set |
| R7 | Calibration burden defeats easy deployment | medium | unusable product | timed novice studies; wizard iteration; report required room-specific training effort |

**Plan B — RF feasibility stop:** if vertical observability fails after Phase 0's bounded
layout revisions, freeze 3D product development and record failed thresholds, layouts and
uncertainty on the owner and in this plan. Ask the user to choose a separately scoped revised
hardware experiment or abandon this 3D approach. Additional sensing hardware, purchases, a
2D-only release or reduced occupancy capacity require an explicit scope decision; none is an
automatic substitute. If class/multiple-occupant gates later fail, apply the same stop-and-decide
rule rather than change the product definition or present simulator/replay success as physics.

## 16. Open Questions

1. **What additional node inventory and usable original firmware path are available?**
   ROM queries identify one ESP32-S3 QFN56 rev 0.2 with 4 MB flash and 2 MB PSRAM; secure boot/
   flash encryption are disabled. A complete 4 MB readback is verified and retained privately
   in ignored local recovery storage; restore rehearsal remains unverified. Original firmware
   compiled and captured real CSI; queue loss and one malformed record remain unresolved.
   The user now reports a board on each of bench, Minisforum, Lenovo and Pi; remote targets,
   recovery and deployment are being verified. Owner: hardware implementer with operator.
   Resolve by: Phase 0 acquisition. Impact: the required number is an experimental finding,
   not a purchase assumption. A suitable existing AP can supply traffic; shared packet alignment
   and spatial calibration still need validation.
2. **Can the Occupant Reference Room supply independent timed body-center xyz truth and safe
   human/pet participation at ≤0.10 m annotation error?** Owner: experiment lead with operator.
   Resolve by: Phase 0 acquisition. Impact: no credible physical oracle; phase remains blocked.
3. **Does multilevel CSI genuinely observe z beyond class/height/location priors under restarts
   and held-out sessions?** Owner: RF/ML implementer. Resolve by: Phase 0 exit. Impact: invoke
   Plan B; collect own measurements, not another project's scores or firmware.
4. **Which species/size envelope is required, and can its two-occupant goals be met with tolerable
   room-specific calibration?** Dogs ≥15 kg are a pilot candidate, not an accepted restriction.
   Owner: product/experiment lead with operator. Resolve envelope before Phase 2 collection and
   performance by Phases 2–4 as measured. Impact:
   keep release blocked; only user can approve reducing scope or expanding hardware.
5. **Is remote USB access necessary and measurably equivalent to direct USB on the available
   hosts?** Owner: deployment implementer. Resolve by: Phase 1 exit. Impact: retain verified
   direct access until remote recovery/quality tests pass; no managed changes without GitOps.

No unresolved question changes the settled exclusion of individual identity or authorizes
copying external application code. Experiment-dependent answers are owned work, not a request
to the user to invent feasibility evidence.

## 17. Revision History

| Date | Change | Author |
| --- | --- | --- |
| 2026-12-14 | Replace experiment-only orientation/identity roadmap with one original Greenfield occupant-class and true-3D product plan; freeze evidence boundary and physical no-go gates. | plan-author under csi-dd30bfa2 |
| 2026-12-14 | Add the admitted live-trace and operator-labeling console; product phases and gates unchanged. | Claude under csi-5fa98548 |
