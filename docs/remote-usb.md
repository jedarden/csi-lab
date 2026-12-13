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
                        bench: USB/IP client
                        flash / log / experiments
```

These are logical hosts, not necessarily three purchased boxes. One host and a
powered hub can cover nearby nodes if ordinary USB cables reach useful, distinct
receiver positions. Putting every board beside one hub limits spatial diversity.
Leave antennas clear of metal, hub cases, and tightly bundled boards, and record
their position/orientation. Use reliable power and data-capable USB cables.

## What to buy or reuse

The first trial should use one Linux-capable host with Ethernet and USB (an existing
small computer or Raspberry Pi can serve), exporting one board through Linux USB/IP.
Bench already has the required kernel module files, but needs user-space tools and
a declarative client setup. Validate this path before buying several units.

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

1. Bench attaches the remote device and can identify the intended USB interface.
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

Bench's NixOS package/module/service changes belong in `declarative-config`. A later
implementation will need the USB/IP client tools, `vhci-hcd`, a stable remote host
identity, and bounded reconnect behavior. The exporting Linux host needs `usbip-host`
and its server tools. No attach/bind command, module load, firewall change, or new
service was run during project bootstrap.

With no remote USB host/device available to test, end-to-end remote flashing remains
unverified. [Linux USB/IP protocol](https://docs.kernel.org/usb/usbip_protocol.html)
describes the underlying transport.
