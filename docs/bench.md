# Bench setup

## Read-only assessment

Checked 2026-12-13 UTC (2026-12-12 in the operator's timezone):

| Item | Observed state |
| --- | --- |
| USB device | One Espressif native USB JTAG/serial device, VID:PID `303a:1001` |
| Serial interface | `/dev/ttyACM1` at inspection; prefer `/dev/serial/by-id/` |
| Exact ESP32 variant | Not established by USB identity; inspect before building firmware |
| Current firmware / CSI output | Not inspected; opening a port can reset the board |
| Existing Spaxel mothership | Inactive; its desired-state configuration deliberately pauses it |
| Python / esptool | Available on bench |
| Python serial package | Not installed in bench's default Python |
| USB/IP command-line tools | Not on bench's default PATH |
| USB/IP kernel modules | `usbip-core`, `usbip-host`, `usbip-vudc`, `vhci-hcd` present on disk |
| USB/IP modules loaded | None observed |

Module files establish kernel support, not a functioning remote USB connection.
No board was reset, flashed, or attached through USB/IP for this assessment. No
paused service was started. Do not infer CSI readiness from USB enumeration alone.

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
2. Use Espressif's `examples/get-started/csi_recv_router` for a single board + AP
   experiment. Source reference inspected at commit
   `8633d67152db2808f141cc1595970aa9cf406045`; no upstream code is vendored here.
   Follow that revision's ESP-IDF/component requirements rather than assuming an
   arbitrary installed IDF version works. Record the chosen target, IDF version,
   upstream commit, and built firmware hash alongside the session.
3. Configure the AP/credentials privately in the firmware build environment. Do not
   commit generated sdkconfig, passwords, board backups, or real serial logs here.
4. Once firmware is provisioned, capture on bench with the optional serial extra,
   or import an existing ESP-CSI text log. See [capture](capture.md).
5. Confirm nonzero valid frames and stable source/channel/PHY grouping. The quality
   summary is a capture check, not a motion detector.

Initial provisioning and firmware backup are pending hardware work. This bootstrap
does not install firmware, an IDF toolchain, a daemon, or a classifier on bench.

## Reuse boundaries

The existing Spaxel repository has firmware and a network receiver; inspect its
active code and actual hardware evidence before choosing a different firmware path.
Its binary replay format needs an explicit adapter before this CLI can import it.
The existing `pose-detection` camera project could supply optional orientation labels
in a later, consented labeling session; no camera is activated by CSI Lab.

Managed bench packages, modules, and services belong in `declarative-config` under
`nixos/bench/`; this repository can describe the desired integration and own an
application deployment bead, but does not mutate bench's NixOS configuration.

Sources: [ESP-CSI](https://github.com/espressif/esp-csi),
[pinned router receiver](https://github.com/espressif/esp-csi/tree/8633d67152db2808f141cc1595970aa9cf406045/examples/get-started/csi_recv_router),
[Spaxel](https://git.ardenone.com/jedarden/spaxel).
