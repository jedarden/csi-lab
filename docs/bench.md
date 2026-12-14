# Bench setup

## Read-only assessment

Initial inventory checked 2026-12-13 UTC. Chip details below were established by
ROM queries and a complete flash read on 2026-12-14 UTC:

| Item | Observed state |
| --- | --- |
| USB device | One Espressif native USB JTAG/serial device, VID:PID `303a:1001` |
| Serial interface | `/dev/ttyACM1` at inspection; prefer `/dev/serial/by-id/` |
| Exact ESP32 variant | ESP32-S3 QFN56 revision v0.2; embedded 4 MB flash and 2 MB PSRAM |
| Current firmware / CSI output | Source-filtered v0.1.3; short native-USB recovery capture received real CSI, with one internal malformed row |
| Existing Spaxel mothership | Inactive; its desired-state configuration deliberately pauses it |
| Python / esptool | Available on bench |
| Python serial package | Not installed in bench's default Python |
| USB/IP command-line tools | Not on bench's default PATH |
| USB/IP kernel modules | `usbip-core`, `usbip-host`, `usbip-vudc`, `vhci-hcd` present on disk |
| USB/IP modules loaded | None observed |

Module files establish kernel support, not a functioning remote USB connection.
The original inventory opened no serial ports. The later ROM identification/readback
used bounded esptool queries and reversible resets after a root-level port-ownership
check found no holders. That identification/readback step wrote no replacement
firmware or eFuse. Later original-firmware provisioning is described below. No USB/IP
was attached, and the operator-paused service remained inactive. Do not infer CSI readiness
from USB enumeration or chip identification alone.

## Verified recovery preparation

Vendor esptool v5.2.0 identified the chip and reported Secure Boot and flash
encryption disabled. A ROM-only full flash read completed successfully: 4,194,304
bytes, independently checked by size and SHA-256. A verified private copy is retained
in ignored `data/recovery/bench-esp32s3-20261214/` on codinghome; the owning bead
records its hash and the original bench artifact path. Backup files are mode 0600
inside a mode-0700 directory and may contain network configuration. Never inspect,
print, or commit their contents. A readback is recovery preparation, not a completed
restore rehearsal or evidence of CSI functionality.

Reproduce the non-invasive inventory from codinghome:

```bash
python3 tools/probe_host.py --ssh bench > data/bench-inventory.json
```

Create `data/` first if it does not exist. This probes USB sysfs, available tools,
and installed/loaded modules; it never opens serial ports. The output stays local.

## Firmware path for the first real capture

1. Establish the exact chip and preserve a recovery image/configuration for the
   installed firmware before replacing it. An esptool chip query can reset the board,
   so it belongs to a scheduled hardware session, not the read-only inventory.
2. Write original application firmware using the documented ESP-IDF CSI APIs.
   Keep callback work bounded, preserve source/channel/clock/sample metadata, and
   queue formatting outside the Wi-Fi task. Pin the standard SDK and record its
   version, application source revision, configuration, and built firmware hash.
   Do not copy vendor example applications or another repository's firmware.
3. Select the receive channel and optional source filter privately. The current
   passive firmware needs no AP credentials or association. Do not commit generated
   sdkconfig, source identities, passwords, board backups, or real serial logs here.
4. Once firmware is provisioned, capture on bench with the optional serial extra,
   or import an existing ESP-CSI text log. See [capture](capture.md).
5. Confirm nonzero valid frames and stable source/channel/PHY grouping. The quality
   summary is a capture check, not a motion detector.

Chip identification and full backup are complete. Reviewed original images were
compiled, loaded with device hash verification, reset, and exercised in short real
captures. Drop counts below use runtime-snapshot deltas, not total capture rows or
an RF packet-loss estimate. The unfiltered v0.1.0 trial recorded 2,202 frames with 223/1,739 observed
candidate queue drops. Buffered v0.1.1 recorded 2,250 frames with 240/2,092 drops;
uncontrolled traffic prevents a causal throughput-improvement claim.

A v0.1.1 build differing only in a private source filter recorded 1,232 valid frames
and one internally malformed CSV row in 30.035 seconds. Runtime snapshots show
2,191 candidates minus 1,110 explicitly filtered = 1,081 selected candidates, with
14 queue drops (1.30%) and 1,066 emitted records; queue occupancy rose 2→3. All valid
frames match the selected source. The malformed row contains joined CSI markers;
the cause remains unresolved. A PHY calibration-load NVS warning also remains.

These are acquisition/transport findings from unlabeled captures, not a loss-free
acceptance result, detection threshold, minimum-object size or 3D performance.
Raw data, source identity and manifests stay private. The filtered v0.1.1 build was
left running after that trial. A later source-preserving v0.1.3 write passed all
device hash checks, but its first post-flash capture was empty. A separate vendor
full-watchdog-reset and native USB setup recovered 424 valid frames in ten seconds,
with one internal malformed row. The
[latest rollout record](remote-usb.md#latest-v013-rollout-and-controller-checks)
tracks the separate native-USB recovery diagnostic and its limitations. No classifier or validated 3D
sensing system exists yet.

## Original implementation boundary

Use vendor interface documentation and standard SDKs as dependencies. Application
firmware, inference, calibration, UI and experiments are developed for this project.
The earlier proposal to reuse other applications is superseded by the user's
[originality requirement](notes/originality.md). An independent physical reference
method still needs to be established for person/pet and 3D evaluation.

Managed bench packages, modules, and services belong in `declarative-config` under
`nixos/bench/`; this repository can describe the desired integration and own an
application deployment bead, but does not mutate bench's NixOS configuration.

API reference: [Espressif CSI documentation](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32s3/api-guides/wifi.html#wi-fi-channel-state-information).
