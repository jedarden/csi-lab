# Experiment protocol

## What is being tested

CSI describes the combined radio channel, including direct paths and multipath.
This does not isolate a person's reflection like a camera pixel. The first question
is whether repeatable orientation information survives changes between sessions.
Identity means recognizing enrolled volunteers; detecting a person is a separate task.

No physical sensing capability has been established by this project's synthetic tests.

## Record enough context

Each recording needs a unique session ID, pseudonymous participant ID where relevant,
activity/orientation label, firmware/source revision, and node identity. Keep a local
session note with node positions/heights/antenna directions, measured floor marks,
AP position/channel/bandwidth, expected packet rate, furniture changes, and other
motion. Do not use identifying participant names in file paths or commits.

Record one labeled condition per capture directory. Face labels are relative to a
fixed room coordinate system: north/east/south/west, not relative to the moving person.
For multiple receivers, save one capture per receiver and share a session ID and
label. Device clocks are independent; host arrival times do not make coherent RF
measurements or prove simultaneous frame alignment.

## Pilot sequence

1. **Capture health.** Collect an empty-room baseline and a walking recording.
   Inspect valid/rejected counts, counter gaps, device timing, and source groups.
   Fix unexpected channel/PHY changes and invalid payloads before fitting a model.
2. **Motion.** Repeat empty/walking blocks across at least five separately started
   sessions. Keep device placement fixed. Fit thresholds on training sessions and
   report false-positive/false-negative rates on held-out sessions.
3. **Orientation at one position.** One person stands on a marked location facing
   four directions for 30 seconds each, in randomized order. Mark transition periods
   outside the captures. Repeat across at least five sessions, including a different
   day. Separately test walking direction if that is of interest; it is a different
   target from stationary facing direction.
4. **Orientation across positions.** Repeat at several marked positions. Test on a
   held-out location to establish whether a model learned orientation or a location
   fingerprint. Add different participants only after the single-person pilot.
5. **Enrolled identity.** Collect repeated, labeled walks from several volunteers
   over different days, with unknown-person trials. Report confusion matrices,
   false accept/reject rates, and the unknown rejection rule. This is pending later
   implementation; current tools provide ingestion and quality reports only.

Thirty-second blocks and five sessions are starting pilot settings, not a statistical
guarantee. Expand only in response to a concrete uncertainty in the measurements.

## Evaluation rules

- Split by complete recording sessions before generating overlapping windows. Keep
  every window from a session in the same split. Fit normalization and feature
  selection using training sessions only.
- Preserve a final untouched test set. Report participant/session counts, room,
  placement, channel, packet rate, and the exact code/firmware revisions with results.
- Compare four-direction predictions with a majority-class baseline and the 25%
  balanced-chance reference. Report macro F1 and a confusion matrix. Bootstrap
  uncertainty by session, not by treating neighboring frames as independent trials.
- Predeclare a useful target before model tuning. A suggested orientation pilot gate
  is macro F1 at least 0.60 across held-out sessions at the fixed marked position;
  passing that gate does not establish accuracy elsewhere or for other people.
- Include a no-person condition and shuffled-label control. Report failures and
  room changes; avoid presenting the best selected recording as typical performance.
- Keep initial features amplitude based. Raw phase has packet-dependent offsets;
  several ordinary ESP32s do not form a phase-coherent antenna array.

## Expansion decision

If the first link is healthy but orientation is ambiguous, add two spatially separated
receivers around the marked area and repeat the same protocol. The same AP can be
the transmitter; alternatively use one controlled ESP32 transmitter plus two or
three receivers. Compare one-link and multi-link results on identical held-out
sessions. Do not promise continuous heading, joint-level pose, or multi-person
tracking based on this classification experiment.

Research precedent: [orientation and activity](https://arxiv.org/abs/2210.05078),
[FreeSense identity](https://arxiv.org/abs/1608.03430),
[DensePose from Wi-Fi](https://arxiv.org/abs/2301.00250). These studies motivate
experiments; their accuracy does not transfer to our hardware or room.
