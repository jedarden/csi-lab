# Smallest repeatably detectable object: original study

Owner: `csi-d14fc094`. Status: deferred by the latest user instruction to focus on
people detection first; no controlled object-size measurements exist. This protocol
is retained for a future specimen study rather than repurposed as a person detector.
The [physical model](feasibility.md) explains why carrier
wavelength does not define a smallest detectable object or a five-inch voxel.

## Question and scope

For a declared specimen family, geometry, material, position, radio link and motion
condition, what is the smallest **tested** object whose presence/change can be
distinguished from the matched empty rig at a frozen false-positive target?

Report stationary presence and object-only motion separately. Small displacement
of a large reflector is not evidence that an equally small object can be detected.
Detection does not establish location, shape reconstruction or body-point resolution.
No universal minimum is assumed: material, shape, orientation, distance, multipath,
source traffic, receiver noise and the observer's own motion all affect the result.

## Apparatus and independent labels

One receiver and a fixed transmitter can begin this study. Use the existing original
receiver and one declared source/PHY group. Three receivers at different positions
and heights can compare link sensitivity; a fourth is not a prerequisite or a
guarantee. Record every antenna position and the specimen position in meters.

Choose a size ladder of the same shape/material, measured independently. A conductive
sphere family is a useful first candidate; separate plastic or water-filled specimen
families can then test material dependence. Suggested exploratory diameters are
80, 40, 20, 10 and 5 mm where physically available; these are test points, not
predicted detection limits or an instruction to purchase equipment.

Use the same holder in empty and object trials. Keep the operator out of scored
windows and let the scene settle after placement. For a moving-object condition,
record the holder/string motion without the object as a matched control. A hand
moving a small object through the room is not an isolated small-object test.

Independent labels must identify trial/session, present versus empty, measured
dimensions and uncertainty, material/shape/orientation, transmitter/receiver/object
positions, motion path/amplitude/frequency, placement/settling/scored times, and
the source capture/configuration/firmware hashes. Keep raw records and labels local.
No known specimens, isolated rig or timed object labels have been supplied yet.

## Frozen analysis and controls

1. Establish empty-holder recordings across independent sessions. Keep source,
   channel, payload/training-field layout and sample indices comparable; account for
   invalid leading samples and gain-policy uncertainty.
2. Before looking at final object trials, freeze a simple original detection
   statistic and threshold. A candidate stationary statistic compares window-median
   per-slot amplitudes to robust empty-rig centers/scales. A motion statistic should
   separately test the declared motion frequency against the moving empty-rig control.
   These are proposed analyses, not an implemented/validated detector.
3. Randomize present/empty blocks and size order; record session, room changes,
   radio traffic and placement confounders. Split whole sessions before windowing.
4. Use held-out empty trials to assess false positives and held-out object trials
   for detection probability. Preserve missing/rejected opportunities as unavailable,
   with an explicit denominator; do not silently score only favorable windows.
5. Apply the same frozen procedure to every candidate size and material. Do not
   assume a monotonic size response or tune thresholds after seeing each result.

Quality gates must precede a size claim. Predeclare acceptable source-frame loss,
minimum usable frames per window, timing/PHY consistency and maximum invalid rows;
match these across empty and object conditions. Current acquisition trials expose
queue loss and one malformed record, so they are not a sensitivity calibration.
The [offline scorer](../evaluation.md) does not yet implement this detector or an
object-trial statistical analysis; do not relabel its synthetic examples as evidence.

## Decision and uncertainty

Proposed confirmation targets are detection probability at least 95% and false
positives at most 1%, with stated confidence bounds. Freeze these before collection.
An exploratory screen can be smaller, but it cannot support the same confidence claim.

For independent binary trials with zero errors, the one-sided 95% exact bounds are
`0.05^(1/n)` for all-success detection and `1 - 0.05^(1/n)` for zero false positives.
Thus 60/60 detections and 0/300 false positives are illustrative minimum counts for
those separate one-sided bounds, not a guarantee of trial independence or combined
confidence. With errors, multiple size comparisons, or correlated sessions, use the
appropriate bounds/session analysis and report uncertainty rather than reuse this shortcut.

Report each tested size/material/position/motion condition, trial/session counts,
false positives, detection, availability and confidence bounds. A smallest successful
tested size is conditional on that setup. If the smallest available specimen passes,
report that tested bound and request smaller specimens; do not declare a universal
minimum. If confidence or controls are insufficient, record an inconclusive result.

## Next physical action

Prepare measured specimens and an isolated empty-holder control, then record timed
present/empty trials using the verified receiver path. Stabilize and characterize
transport quality before scoring them. The current unlabeled ambient captures prove
acquisition only and cannot answer the object-size question.
