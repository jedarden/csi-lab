# Original CSI feasibility protocol

Status: analytical derivations and proposed experiments. Real CSI acquisition has
been observed; no occupant detection, classification, localization or minimum-object
result has been established. The [smallest-object study](detectability.md) is the
user's current priority.

## The measurement is not a five-inch sphere

Using the defined speed of light, `lambda = c / f` at 2.4 GHz is about 0.125 m,
or 4.92 inches. This is a carrier wavelength. A simple multipath model is
`H_k(t) = sum_p a_p(t) exp(-j 2 pi f_k tau_p(t)) + noise`: paths combine at each
measured subcarrier. It does not assign a spatial pixel to a body part.

Bandwidth sets a different delay-separation scale: `1/B` is 50 ns at 20 MHz.
That corresponds to about 15 m of total propagation-path difference. The familiar
monostatic radar range example divides by two (about 7.5 m); an ESP32 transmitter/
receiver pair has different geometry. This calculation is not a bound on a trained
location estimator's error and is not a promise of direct CSI ranging. Subwavelength
motion sensitivity likewise does not imply separately resolved body voxels.

Espressif documents subcarrier frequency responses and the imaginary/real sample
order; [its API guide](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32s3/api-guides/wifi.html#wi-fi-channel-state-information)
is an interface reference. [TI's bandwidth discussion](https://www.ti.com/lit/wp/spyy005a/spyy005a.pdf)
explains the monostatic range example. The interpretation above is our analysis,
not an imported sensing algorithm or a hardware accuracy claim.

## Questions, hypotheses, and controls

| ID | Hypothesis to test | Control that could disprove it | Report |
| --- | --- | --- | --- |
| H1 | Own original receiver firmware obtains repeatable CSI from the intended source | Empty room across restarts, same source/channel/PHY; check for transport artifacts | Valid rate, rejects, gaps, timing, configuration and source stability |
| H2 | Multiple spatial links contain height information beyond horizontal position and class | Same x/y at independently measured different z; held-out sessions/positions; compare fixed-height and class-height baselines | Absolute x/y/z and 3D error distributions, coverage, uncertainty |
| H3 | Person versus large-pet discrimination survives subject and session changes | Held-out people/pets; crouched/sitting people and naturally overlapping pet body heights | Confusion matrix, macro F1, unknown fraction and sample/session counts |
| H4 | Occupant detections reject unrelated motion | Empty room, fan/curtain or ordinary moving-object controls, then true occupants | False-positive exposure, misses, latency and unavailable intervals |
| H5 | Fusion improves information instead of learning the room/session label | Same held-out test sessions, single-link versus multi-link ablation; unseen marked positions | Paired position/classification errors and per-session uncertainty |
| H6 | Transport/recovery does not fabricate movement or precision | Direct USB baseline, remote USB interruption, missing node, stale data and reconnect | Gaps, duplicates, stale latency, false tracks and recovery time |

Start spatial comparisons with a common transmitter and three receivers at measured
positions and different heights; compare a fourth when available. Evaluate the full
transmitter/receiver geometry rather than assuming a node-count formula guarantees
3D observability. One receiver plus a source can begin the object-detectability study.

## Ground truth and splits

Declare the physical point whose position is scored before collecting data, use the
same definition for people and pets, and record its uncertainty. A body-center label
requires independent measurement; floor contact is not a body-center z measurement.
Use measured node coordinates, surveyed target positions/heights, and independently
annotated occupied/empty and person/pet labels. Select a practical reference method
before the 3D trial; any temporary labeling sensor is separate from product input.

Keep recordings and pseudonymous labels local. Record firmware, SDK and source
revision; node placement and antenna orientation; radio settings; room changes;
packet/transport quality; reference method and its uncertainty; subject/session IDs;
and train/validation/test assignment. Split whole sessions before windowing. Final
test subjects and marked positions must remain untouched by tuning and calibration
model fitting; declared coordinate-frame calibration itself is recorded separately.

## Decision protocol

Freeze numeric release targets and the reference method before tuning; the
[application plan](../plan/plan.md) records draft engineering targets and decisions.
Score all ground-truth opportunities, including missing estimates, so abstention
cannot improve apparent accuracy without reducing reported coverage. Report error
in each axis and 3D, classification independently, sample counts, session variation,
and the unknown/stale proportion. Report measurements separately from predictions.

If vertical results fail to improve on fixed-height/class-height controls on held-out
data, record the result as no demonstrated 3D capability. Change placement or the
experimental design within the authorized product scope, then rerun the named
comparison. Do not replace missing z with a class lookup or silently rename a 2D
result as 3D. A need for different sensing hardware is a product-scope decision,
not permission to purchase or substitute sensors automatically.
