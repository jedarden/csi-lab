# Remote USB and receiver placement

Distributed ESP32s improve coverage by observing different transmitter-to-receiver
paths. Network access to each USB host serves a different purpose: a controller can
flash, collect serial logs and recover boards placed away from its own USB ports.
The verified initial path uses SSH, with each host handling its local USB device.

## Recommended topology

```text
AP or controlled Wi-Fi transmitter
    ~~~ receiver A          ~~~ receiver B          ~~~ receiver C
           | USB                  | USB                  | USB
        USB host A             USB host B             USB host C
           +---------------- wired Ethernet ----------------+
                                  |
                        bench: experiment controller
                        SSH flash / log / experiments
```

These are logical hosts, not necessarily three purchased boxes. One host and a
powered hub can cover nearby nodes if ordinary USB cables reach useful, distinct
receiver positions. Putting every board beside one hub limits spatial diversity.
Leave antennas clear of metal, hub cases, and tightly bundled boards, and record
their position/orientation. Use reliable power and data-capable USB cables.

## What to buy or reuse

Existing computers can provide the USB hosts. Read-only inspection on 2026-12-14
verified reachable Minisforum and Lenovo Debian 12 hosts and a Raspberry Pi 3B
running NixOS with failover DNS. Each has a USB host controller. USB/IP modules are
available, but its command-line tools are absent. Detailed access/inventory stays
private; no services, bindings or network configuration were changed by inspection.

Use host-local serial capture and flashing controlled over SSH. The host beside
each board handles USB reset and re-enumeration. The initial trials below were
orchestrated from codinghome; the intended bench controller still needs its host
mapping/trust/account setup. Provision the required
tools/account/host trust through the applicable managed-host workflow. Existing DNS,
camera and cluster workloads retain priority and must remain healthy.

Three ESP32 receivers, with a suitable access point transmitting, are a candidate
spatial experiment. A fourth receiver is optional if measured height
accuracy or coverage calls for it. If an ESP32 is the transmitter, subtract it from
the receiver count. No node count guarantees 3D sensing. The smallest-object study
can start with one receiver and one source; do not make more hosts a prerequisite.

Use full USB/IP when a bench tool specifically requires a local virtual USB device.
Bench already has the kernel module files but needs user-space tools and a client
setup. Test a single board end to end before deploying this alternative to all hosts.

A commercial USB device server is also possible, provided it explicitly supports a
Linux client on bench and serial/JTAG devices. "USB over Ethernet" may mean a paired
extender using dedicated cable rather than a device reachable over an IP network.
Those are different purchase categories. Printer-only servers and Windows-only
clients do not meet this setup's requirements.

## Verified four-board acquisition

On 2026-12-14 all four attached boards were identified and their original 4 MB flash
images backed up privately before replacement. The three newly attached boards were
flashed over SSH with our original v0.1.2 firmware; vendor verification matched all
three written images on each board. Bench retains its previously tested v0.1.1
source-filtered build. No USB/IP transport was used.

| USB host | Measured chip | Application transport | Short real capture |
| --- | --- | --- | --- |
| Bench | ESP32-S3 rev 0.2 | native USB | 1,232 valid / 1 malformed, earlier filtered v0.1.1 trial |
| Lenovo | ESP32-S3 rev 0.2 | native USB | 1,966 valid / 1 rejected odd-length record, 30.001 s |
| Minisforum | ESP32-D0WDQ6-V3 rev 3.0 | CP210x UART, 460800 8N1 | 866 valid / 0 malformed, 30.006 s |
| Pi | ESP32-D0WDQ6-V3 rev 3.0 | CP210x UART, 460800 8N1 | 1,441 valid / 6 malformed, 30 s requested |

The new captures are real and unlabeled; their software producer, importer and
summary checks passed. These counts reflect different uncontrolled traffic, not a
comparison of receiver sensitivity. Lenovo had 23 source/PHY groups, Minisforum 16,
and Pi 25. Select a declared common source and compatible PHY before any spatial or
object comparison. The operator reports that these nodes are in different rooms,
at approximate mounting heights of 2 ft (Lenovo/Minisforum), 3 ft (Bench) and 4 ft
(Pi). These are deployment notes, not independently measured antenna coordinates.
Treat the current captures as separate room probes; common-source coverage and a
calibrated geometry for one 3D sensing space are unverified. Simultaneous or
synchronized four-node acquisition is not established.

Regular diagnostic intervals, excluding buffered startup counts, reported:

| Host | Observed interval | Candidate delta | Emitted delta | Queue drops | Output errors | Queue start → end |
| --- | --- | --- | --- | --- | --- | --- |
| Lenovo | 25.030 s | 1,670 | 1,650 | 23 (1.38%) | 0 | 9 → 6 |
| Minisforum | 25.060 s | 717 | 717 | 0 | 0 | 2 → 2 |
| Pi | 25.080 s | 1,505 | 1,202 | 289 (19.20%) | 0 | +14 records |

These are application queue-drop fractions, not RF packet-loss estimates. Zero
reported output errors does not establish intact transport. Lenovo's rejected
odd-length record is internal; its cause is unknown. Pi had one startup UTF-8
failure, four internal CSV rows interrupted by watchdog logs and one final partial
row. The watchdog reported IDLE1 starvation while the exporter ran on CPU1; SDK
early logging bypassed normal stream locking and split the rows. A v0.1.3 scheduling
fix was flashed and repeated for 60 seconds: 1,899 valid frames, zero watchdog events
and zero internal malformed rows, with startup noise and a final partial row still
rejected. Its ordinary 55.30-second interval retained 1,928 / 3,715 queue drops
(51.90%); it does not establish reliable throughput. No controlled RF comparison
was made. Minisforum's clean short interval does not establish
sustained reliability. See [Bench's prior trials](bench.md) for its known drops and
joined malformed row.

Pi's failover DNS answered functional UDP and TCP queries from bench before and
after provisioning/capture; DNS and camera services remained active with no failed
units. No host configuration, service, network or serial-group changes were made.
Vendor tools use isolated private environments or an exact signed Nix cache closure;
this is not a permanent deployment. Pi's initial local package evaluation caused
temporary memory pressure and was stopped; evaluation moved off-host before the
small cached tool closure was fetched. Final health checks passed.

Detailed inventories, access addresses, source identities, full recovery images,
raw logs and build/flash/capture manifests remain in ignored private `data/` paths,
referenced by owning bead `csi-dd30bfa2`. The current bench-origin SSH probe could
not resolve the Minisforum/Lenovo aliases and rejected the unregistered Pi host key;
no trust bypass or automatic enrollment was used. Bench's native controller setup,
longer captures on the other hosts and interruption/reboot recovery gates remain open.

[VirtualHere](https://www.virtualhere.com/usb_client_software) offers a Linux console
client and a [Linux server](https://www.virtualhere.com/usb_server_software); it is an
alternative to evaluate, not a tested recommendation for our exact board. Check
current licensing and device limits before buying. Native Linux USB/IP avoids
depending on a vendor client. Do not assume the two protocols are interchangeable.

## Latest v0.1.3 rollout and controller checks

Lenovo and Minisforum now run v0.1.3 with verified image writes and unchanged
board identities/security flags. Their separate 30-second probes recorded:

| Host | Valid / malformed | Ordinary report interval | Application queue drops |
| --- | --- | --- | --- |
| Minisforum | 101 / 1 startup UTF-8 error | 25.24 s; 83 candidates and 83 emitted | 0 / 83 |
| Lenovo | 1,960 / 1 internal joined CSV row | 25.02 s; 1,751 candidates and 1,695 emitted | 60 / 1,751 (3.43%) |

Neither reported watchdog events. Lenovo's joined row occurs at a buffered-startup
to live-data transition, with about 61.6 seconds of device time missing. Its full
90.07-second counter span is not a 30-second live measurement; the table uses only
the regular report subrun after the gap. This startup/framing problem remains open.
Bench's equivalent source-preserving v0.1.3 image passed independent checks and
all three device hash verifications during its single write. Its first 30-second
post-flash probe produced zero bytes, so runtime/source-match/watchdog quality is
unavailable. The paused mothership remained inactive and the unrelated Samsung
interface was not opened. A separate vendor full-watchdog-reset plus native
read/write/no-flow/modem-release setup recovered 424 valid frames in ten seconds.
Startup confirmed v0.1.3 and the enabled filter; all frames match that source,
across six PHY groups. Its 5.05-second report interval had 422 total minus 232
filtered = 190 selected candidates, 190 emitted and zero drops/output errors/queue
change. One internal malformed CSV row remains. Both subprocesses and exact
311,205-byte read/sent/raw agreement passed. The prior empty capture stays failed;
this combined diagnostic does not isolate a single setup cause or establish
sustained native-USB integrity. The vendor distinguishes core RTS reset from
full-system watchdog reset for this interface in its
[reset-mode documentation](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/advanced-options.html#reset-after-operation-after).

A subsequent 30-second invocation of the reusable controller against that v0.1.3
Bench image also passed all subprocesses and byte checks: 904,680 bytes, 1,236 valid
frames, one early internal joined row and one final partial row, with zero task
watchdog events. Regular 25.060-second reports had 1,823 total minus 782 filtered =
1,041 selected candidates, 1,012 emitted and 28 queue drops (2.69%); queue occupancy
rose by one and output errors remained zero. Native-USB acquisition is recovered,
but its framing and throughput gates remain open.

Pi's source-filtered v0.1.3 first produced no CSI or periodic diagnostics through
the non-reset controller, despite correct filter syntax and successful byte
transport. A separate 10-second cached-pyserial reset/setup diagnostic restored 152
valid selected-source frames, with zero drops in its 74-selected-candidate interval.
Several setup variables changed, so the exact cause was not isolated.

The reusable controller now offers an explicit classic-UART reset/setup mode.
Its 60-second Pi trial recorded 994 valid frames, one source/PHY group, startup
encoding noise and a final partial row, with no internal malformed rows or watchdog
events. All valid sources match the configured filter. Twelve reports span 55.270 s:
3,451 total minus 2,541 explicitly filtered = 910 selected candidates, 910 emitted,
zero queue drops, zero output errors and zero queue change. Read/sent/raw counts
all equal 471,605 bytes, and terminal restoration and all subprocess exits passed.
The single 30-minute follow-up also passed: 1,800 seconds requested,
1,800.00275 seconds producer elapsed, all subprocess exits zero and terminal
restoration acknowledged. Read/sent/raw counts equal 14,088,007 bytes. There were
29,691 valid frames, all matching the configured source, one startup encoding
error, zero internal malformed rows and no task-watchdog/abort/reboot markers.
Ordinary reports span 1,799.55 seconds: 118,766 total minus 89,077 explicitly
filtered = 29,689 selected candidates/emitted records, with zero invalid,
oversized, queue-drop or output-error deltas. Queue occupancy started and ended
at zero. Eight health checks passed, including functional pre/mid/post DNS queries
from Bench over UDP and TCP; DNS and camera services stayed active at those checks.

Source identity stayed fixed, but PHY did not: 29,619 legacy frames, 71 HT MCS7
frames and one HT MCS6 frame formed three broad quality signatures. The stricter
analysis separates the two MCS7 guard-interval settings, giving four groups. With
the default input policy, the legacy group supplied 1,766 available one-second
windows out of 1,800; sparse windows and final partial windows stay unavailable.
No reference model was fitted and person presence remains unknown. The private
analysis is under `data/hardware/pi-esp32-v0.1.3-filtered-20261214/soak-verification/`.

The same controller's earlier native-USB Bench repeat preserved 919,325 bytes with
all subprocesses successful, 1,280 valid frames, one early internal odd-length row
and a final partial row. This establishes that short byte-transport check, not
perfect source framing. See the [controller guide](remote-capture.md) and
[iteration log](notes/people-first-20261214.md) for preserved failures and fixes.

All recordings remain unlabeled. Clean channel acquisition alone does not establish
people detection, still-person sensitivity, body-part resolution or 3D coordinates.

## One-board acceptance trial

Before scaling out, demonstrate all of these using the actual board and host:

1. Bench addresses the intended host/USB interface over SSH, or attaches that
   specific exported device when testing USB/IP.
   Inventory is refreshed after resets; a fixed `ttyACM` number is not an identity.
2. The chip query succeeds repeatedly, with serial control/reset operations working.
3. Preserve the existing firmware/configuration, then flash an approved test image
   and verify its firmware hash/boot log. Validate reset and re-enumeration behavior
   across application and bootloader modes.
4. Capture serial CSI for 30 minutes at the chosen baud/packet rate. Compare valid
   frames, counter gaps, and timing against a direct-USB baseline.
5. Recover after a network interruption, USB disconnect, and planned host reboot.
   Ensure recovery reattaches the intended board, not a neighboring device.
6. If remote power cycling is required, test a hub with verified per-port switching.
   USB/IP alone does not provide power control or press physical BOOT/EN buttons.

The native Espressif USB interface and USB-to-UART bridge boards can behave
differently during reset. Test the specific board rather than relying on a generic
ESP32 compatibility claim. Match the host baud to the actual UART firmware profile;
the verified v0.1.2 classic ESP32 profile uses 460800. Native USB's nominal baud is
not a physical UART throughput setting.

## Integration boundary

Only one process/client should own a board while flashing or collecting serial logs.
Keep the USB export on the private management network and restrict clients: it is
device access, including firmware writes. Prefer a wired transport so USB traffic
does not change the Wi-Fi traffic being measured.

Bench's NixOS package/module/service changes belong in `declarative-config`. For
the SSH path, provision narrowly scoped accounts, host trust, serial access and
vendor tools on the USB hosts. For the optional USB/IP path, provision client tools,
`vhci-hcd`, stable host/device identity and bounded reconnect; exporters need
`usbip-host` and server tools. No attach/bind command, module load, firewall change,
or new USB-sharing service was run during project bootstrap.

Host-local flashing/capture over SSH is verified for these short initial probes.
USB/IP attachment and its recovery behavior remain unverified.
[Linux USB/IP protocol](https://docs.kernel.org/usb/usbip_protocol.html) describes
that optional transport.
