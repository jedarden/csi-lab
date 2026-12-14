# Remote USB and receiver placement

Distributed ESP32s improve coverage by observing different transmitter-to-receiver
paths. A USB network connection serves a different purpose: bench keeps access to
flashing, serial logs, and recovery after boards are placed away from its USB ports.
It is a useful part of this setup, even if the eventual CSI stream uses Wi-Fi.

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

Start with host-local serial capture and flashing controlled over SSH from bench.
The host beside each board handles native USB reset and re-enumeration; bench
collects the streams and invokes narrowly scoped commands. Provision the required
tools/account/host trust through the applicable managed-host workflow. Existing DNS,
camera and cluster workloads retain priority and must remain healthy.

Three ESP32 receivers on these three hosts, with a suitable access point transmitting,
are a candidate spatial experiment. A fourth receiver is optional if measured height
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
ESP32 compatibility claim. Start conservatively at 115200 baud, then increase only
after stable flashing and capture are established.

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

With no remote USB host/device available to test, end-to-end remote flashing remains
unverified. [Linux USB/IP protocol](https://docs.kernel.org/usb/usbip_protocol.html)
describes the underlying transport.
