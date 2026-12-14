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
early logging bypassed normal stream locking and split the rows. A scheduling fix
and measured repeat are pending. Minisforum's clean short interval does not establish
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
30-minute captures and interruption/reboot recovery gates remain open.

[VirtualHere](https://www.virtualhere.com/usb_client_software) offers a Linux console
client and a [Linux server](https://www.virtualhere.com/usb_server_software); it is an
alternative to evaluate, not a tested recommendation for our exact board. Check
current licensing and device limits before buying. Native Linux USB/IP avoids
depending on a vendor client. Do not assume the two protocols are interchangeable.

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
