# People-first acquisition and analysis log

Owner: `csi-dd30bfa2`. The operator requested autonomous iteration, multiple
approaches when uncertain, and recorded failures/backtracking. Latest priority:
detect people first; the separate smallest-specimen study is deferred. Detection
does not establish body-part localization or a five-inch spatial resolution.

## Verified foundation

All four attached ESP32s produced real CSI with our original application firmware.
Full private flash backups preceded replacement; vendor device hash checks passed.
See the [four-host results](../remote-usb.md#verified-four-board-acquisition) for
versions, transports, counts and failed quality checks. The nodes are in different
rooms, with operator-reported approximate mounting heights. Treat these as separate
room experiments until common-source coverage and calibrated geometry are measured.

Raw data, source identities, host access details, recovery images and manifests
remain in ignored private `data/` directories. Public source contains no participant
recordings or copied application code. Standard SDK APIs are dependencies.

## Attempts and backtracking

| Attempt | Observation | Decision |
| --- | --- | --- |
| First original native-USB exporter | Real CSI; 223 queue drops / 1,739 candidate callbacks in its observed interval | Preserve baseline; do not describe reception as lossless |
| Interrupt-driven USB and larger bounded queue | Real CSI; 240 / 2,092 queue drops with different ambient traffic | No causal throughput improvement established; larger queues cannot fix sustained overload |
| Explicitly select one transmitter | Real CSI; 14 / 1,081 selected-candidate drops and one joined malformed row | Selection reduces workload but does not prove intact transport; retain both earlier all-source trials |
| Target-specific v0.1.2 native-USB / UART profiles | All three additional nodes flashed and received CSI; Minisforum clean during its short measured interval, Lenovo/Pi retained errors | Use measured target profiles; do not generalize one room's traffic or one short interval |
| Interpret Pi's four internal broken rows as truncation | Raw inspection found watchdog error/backtrace messages splitting each row; retained prefix plus suffix parses with original declared length | Correct the diagnosis to diagnostic interleaving; preserve original raw bytes and parser rejection |
| Trace watchdog source | Every event reports IDLE1 starvation while `csi_export` runs on CPU1; exact ELF backtraces enter the UART write/ring-buffer path | Fix scheduler starvation while retaining watchdog and diagnostic/drop visibility |
| Reusable controller on Bench without a device selector | Two serial interfaces exist, including an unrelated device; the controller refused to open either | Select the independently identified ESP32 by its exact stable USB identity |
| Reusable controller on Pi with default runtime | Pi has no `python3` on its default SSH path | Use the already cached exact Python interpreter through an explicit option; do not install a system package |
| Bench controller deadline | Importer succeeded but producer failed: five already-read final bytes were not sent after the read/write deadline expired | Preserve failed status and raw prefix; add a bounded final drain with strict read/sent/raw agreement |
| Deadline-corrected Bench controller | All subprocesses passed; 919,325 bytes matched read/sent/raw with terminal restoration, 1,280 valid frames and two rejected rows | Byte transport passed this probe; early native-USB record corruption still needs separate treatment |
| Filtered Pi without explicit application reset | Transport passed for 60 s but captured only a 65-byte numeric tail: no CSI, periodic headers or diagnostics | Acquisition failed; valid filter syntax rules out the initial configuration-error hypothesis; run one separate short reset/setup diagnostic |
| Local timeout regression | One local full-suite run lost the fixture's final partial line, although Bench's full suite passed | Treat as a real producer-stop/consumer-EOF cleanup race; add a bounded EOF drain before interrupting the importer, retaining the exact-byte assertion |
| Bench v0.1.3 startup after native-USB flashing | Image checks passed but the first capture was empty | Vendor full-watchdog-reset plus native setup restored 424 valid frames in a separate diagnostic; preserve the failed attempt and avoid claiming one isolated cause |
| Current native-USB controller on recovered Bench | 1,236 valid frames; exact 904,680-byte accounting; one early internal joined row and final partial row; 28 / 1,041 selected-candidate queue drops | Recovery works for this short check; source framing and throughput remain unresolved |
| Private filtered SDK build | First exact-image pull failed with a missing container lease | One bounded retry succeeded; no daemon/configuration change or floating SDK version |

The SDK watchdog's early/ROM logging bypasses normal stream locks, explaining why
`fwrite` can report success while diagnostics interrupt a CSV row. The original
raw recordings are unchanged. Reconstructing rows for diagnosis does not make the
original parser input clean or count as a new accepted capture.

Lenovo's rejected row declares 128 bytes but contains 263 exported integers. It
occurs between stale early-boot records and a much later live record. The pinned
USB VFS can drop characters under host backpressure while its outer writer reports
the requested size. This supports a startup/backpressure hypothesis; it does not
prove the exact splice cause. A scheduler change alone cannot be claimed to fix it.

## Current iteration

Firmware v0.1.3 adds a real one-tick pause after at most eight dequeued records,
including failed exports. A zero-tick delay or `taskYIELD` would leave a ready
higher-priority exporter ahead of idle. Raw samples, callback work, queue bounds,
CSV fields, watchdog configuration and drop counters remain intact. Both SDK
builds and the production formatter/exporter harnesses passed. The Pi's single
60-second v0.1.3 regression recorded 1,899 valid frames, startup UTF-8 noise and a
final partial row, with zero internal malformed rows or watchdog events. DNS and
camera services remained healthy. This is a bounded scheduling regression result.

Transport remains inadequate: its ordinary 55.30-second interval reported 3,715
candidates, 1,755 emitted and 1,928 queue drops (51.90%), with 32 additional queued
records and zero output errors. Ambient traffic and PHY mix were uncontrolled, so
the change from the prior trial is not a causal throughput measurement. Preserve
this failed quality result. The subsequent filter experiment retained the same
code and counters. Its initial non-reset controller attempt failed acquisition;
the separately recorded combined reset/setup diagnostic restored reception.
The reusable controller's explicit UART reset mode then recorded 994 valid frames
in 60 seconds, all from one configured source/PHY group. There were no internal
malformed rows or watchdog events; startup encoding noise and the final partial
row remained rejected. Ordinary reports span 55.270 seconds: 3,451 total minus
2,541 explicitly filtered = 910 selected candidates, 910 emitted and zero queue
drops/output errors/queue change. Read/sent/raw counts all equal 471,605 bytes.
The single 30-minute follow-up completed: 29,691 valid frames and exact
14,088,007-byte read/sent/raw agreement, zero internal malformed rows, zero task
watchdog/fatal markers and zero selected-candidate queue drops. A startup encoding
error remains in the raw log. Pre/mid/post DNS checks and eight host health samples
passed. The source stayed fixed but three broad PHY signatures were observed;
the stricter feature extractor separates short/long guard intervals into four
groups. The legacy group has 1,766 available one-second windows out of 1,800 under
the default policy; sparse/partial windows stay unavailable. No people labels or
real reference model were created. See the [complete report](../remote-usb.md#latest-v013-rollout-and-controller-checks).
The selected-link recording also passes the original feature extractor's default
input policy for 59 of 60 one-second windows; the last partial window remains
unavailable. This checks processing availability, not person-detection accuracy.

Reusable SSH capture and two original exploratory analysis methods are implemented.
All 67 Python tests pass on codinghome and Bench, including deterministic deadline,
EOF-cleanup and reset-sequence regressions. Both production C harnesses pass.
The [analysis guide](../presence.md) records the candidates, gain confounding and
the many sparse source/PHY windows in unlabeled captures. No real reference model
or thresholds have been fitted. Empty-room labels must be supplied by an operator; an unlabeled room is
not an empty reference. Candidate amplitude changes and temporal variability can
reflect a person, gain changes, interference or other scene changes. Channel-change
scores alone do not establish person presence or reliable detection while still.

## Physical acceptance still required

Record independently timed empty-room, entry, movement, standing-still and exit
trials in one declared room, over separate sessions. Freeze thresholds using empty
reference/validation data before held-out person trials. Preserve missing or
rejected windows and failed trials. Compare approaches on the same held-out
opportunities; report false positives, missed people, availability and uncertainty.
No human labels, accuracy figures or body-part resolution are inferred while the
operator is unavailable.
