# First people-detection trials

Current goal: establish whether original CSI features reliably distinguish an
empty room from a room containing a person. The four available nodes are in
different rooms. Start with one declared room and source; simultaneous multi-room
data and different mounting heights do not establish 3D geometry.

## Before recording

Use the reviewed firmware and a unique stable USB identity. Confirm capture quality,
watchdog health, source/channel/PHY grouping and device timing. Preserve rejected
rows and missing windows. Record receiver/transmitter positions, furniture, doors,
fans and other sources of scene change. A successful process exit with valid CSI
does not establish that the stream meets a sensing-quality gate.

Choose the room while the operator is available. An unattended or unlabeled room
must stay unlabeled, even if its signal appears quiet. Enter `empty` only after
independent confirmation that no person or pet occupies the scored room. Keep
physical labels and session metadata private.

## Collection sequence

1. **Empty reference:** leave the room and let placement/door motion settle. Record
   a bounded session with an independently confirmed empty label.
2. **Empty validation:** start a separate empty session. Freeze the chosen feature
   definitions and thresholds with reference/validation data before inspecting
   held-out person trials. A small calibration is exploratory; it cannot establish
   a low false-positive guarantee.
3. **Person moving:** record independently timed entry, movement and exit. Exclude
   unsettled transition margins declared in advance. The label describes presence,
   not a named identity.
4. **Person still:** record separate held-out sessions standing, sitting and, later,
   lying still. Evaluate settled intervals independently from entry/motion. A motion
   indicator that goes quiet while a person remains is not a successful presence
   detector.
5. **Confounder controls:** repeat empty-room trials with declared ordinary scene
   changes, such as a moving fan or door. Do not assign an empty label while an
   operator is actually in the scored room manipulating the control.
6. **Repeat sessions:** vary time and independently started sessions before making
   a reliability claim. Keep all windows from one session in the same split.

Record actual presence/transition times from an independent observer or another
explicitly authorized laboratory reference. Neither the CSI score nor host ingest
time supplies physical ground truth. If reference timing is unavailable, retain
the capture for exploration without claiming supervised detection accuracy.

## Compare and decide

Compare the same held-out opportunities using each frozen analysis method.
Report false positives on confirmed empty intervals, missed people during both
motion and stillness, unavailable windows, source/PHY consistency and confidence
bounds at the session level. Retain the null result if channel-change scores do
not distinguish occupants from confounders. Threshold changes require a new
validation/test split rather than reusing the inspected test result.

Body-part experiments come later: hold the person's position and other movement
constant, vary one independently labeled movement, and include matched controls.
Sensitivity to a hand movement does not establish a hand-shaped point cloud,
separate body-part coordinates or a minimum spatial pixel size. Classification,
body-part resolution and measured xyz remain unverified until separately tested.
