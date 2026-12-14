# Technical references and original research

Our design and experiments follow the user's product requirements: detect people
and large pets, distinguish those classes, and estimate their positions in 3D.
The [feasibility protocol](feasibility.md) defines our own hypotheses, controls,
measurements, and failure criteria. The current priority is
[people detection](../people-trials.md); the [smallest-object study](detectability.md)
and pet-envelope work are deferred. Original
firmware has acquired real CSI, but no controlled object-size or localization
result has been established.

We do not copy other repositories' application code, firmware, models, feature lists,
interfaces, datasets, or research results. Published engineering knowledge is cited
as background; it does not establish accuracy on our hardware. See
[provenance](../notes/originality.md) and the [application plan](../plan/plan.md).

| Reference | Reason to consult it | Boundary |
| --- | --- | --- |
| [Espressif CSI API documentation](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32s3/api-guides/wifi.html#wi-fi-channel-state-information) | Documented sample representation, CSI configuration, callback constraints | API reference only; original application code must be written and tested here; matches the prototype SDK build version |
| [Espressif Wi-Fi guide v5.4](https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32s3/api-guides/wifi.html) | Chip-specific radio modes and bandwidth constraints | Verify against the pinned SDK selected for the actual board |
| [TI radar fundamentals](https://www.ti.com/lit/wp/spyy005a/spyy005a.pdf) | Distinguish bandwidth-limited delay/range separation from wavelength | Radar geometry is not automatically ESP32 bistatic CSI ranging; no precision guarantee transfers |
| [Linux USB/IP protocol](https://docs.kernel.org/usb/usbip_protocol.html) | Standard remote USB transport and device access | Does not establish reset/re-enumeration/flash recovery for our board |

Standard dependencies such as ESP-IDF and pyserial retain their own licenses and
versions. Reading interface documentation is separate from importing an example
application. The legacy ESP-CSI text-log format is an interoperability input to our
original parser, not a plan to copy the ESP-CSI example firmware.

For new findings, record the question, source/date or experiment revision, physical
conditions, measurements and uncertainty, controls, and resulting decision. Mark
derivations, hypotheses, synthetic checks, and physical observations separately.
Claims of globally novel science would need independent evidence; originality here
means our own requirements-driven design, implementation, experiment execution,
and honestly attributed results.
