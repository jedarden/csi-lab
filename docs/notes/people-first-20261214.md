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
CSV fields, watchdog configuration and drop counters remain intact. Compile and
host harness results are separate from the pending measured Pi regression.

Reusable SSH capture and two original exploratory analysis methods are being
prepared. Empty-room labels must be supplied by an operator; an unlabeled room is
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
