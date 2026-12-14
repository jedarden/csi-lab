# Original ESP32 / ESP32-S3 CSI acquisition

This is original CSI Lab application code using Espressif's standard ESP-IDF
v5.4.4 SDK. It receives on a fixed channel, queues complete raw CSI records,
and exports CSV for the existing host importer. It has no sensing model and
does not estimate presence, class, position, or identity. Compilation is not
evidence of real CSI reception. The first v0.1.0 hardware trial received real
CSI but showed transport queue drops. The v0.1.1 repeat also received real CSI
and retained drops; a throughput improvement has not been established.
Version 0.1.2 has now received real CSI on Lenovo, Minisforum and Pi. The
[four-host probe record](../docs/remote-usb.md#verified-four-board-acquisition)
reports short intervals, drops and rejected records, including failed integrity
checks. No controlled sensitivity or sensing performance is established.

## Targets and receive behavior

Version 0.1.2 supports the measured 4 MB boards with explicit console profiles:

| Profile | Measured boards | Console | Host capture setting |
| --- | --- | --- | --- |
| `config/esp32s3-usb.defaults` | bench and Lenovo: ESP32-S3 QFN56 rev 0.2, 2 MB PSRAM | native USB Serial/JTAG | 115200 (USB line-coding hint) |
| `config/esp32-uart.defaults` | Minisforum and Pi: ESP32-D0WDQ6-V3 rev 3.0, CP210x bridge | UART0, TX GPIO1 / RX GPIO3 | 460800 baud, 8N1, no flow control |

Both use the same original acquisition/CSV implementation and fixed 4 MB flash
configuration. PSRAM is not enabled or required. Common settings remain in
`sdkconfig.defaults`; a target/console overlay must be selected explicitly for
each fresh build. The C driver selection follows the SDK **primary console**
configuration, so a future S3 UART build follows the UART path too. USB CDC,
console-none and other unsupported primary console choices fail compilation.
CMake admits the USB driver dependency only for the S3 target because IDF
expands component requirements before console Kconfig is available. The UART
dependency works for both targets; classic ESP32 has no USB Serial/JTAG
peripheral. The ESP32 overlay uses the SDK custom-UART selection with its
normal UART0 pins, because the default-UART choice fixes the SDK baud at
115200 and ignores a different baud default.

Select the unique `/dev/serial/by-id/` device at capture time; saved `ttyACM`
or `ttyUSB` numbers may change. Native USB does not have the physical UART
throughput implied by its host baud setting. UART has a real bandwidth ceiling:
460800 8N1 permits at most 46080 payload bytes/s before other overhead. A CP2104
bridge does not make sustained overload lossless. The startup log identifies
target, primary console, UART port, actual configured UART baud (zero for
native USB), and TX/RX ring sizes. ROM/boot output may precede application
output and use its own baud behavior.

The station radio starts without association, scanning, SSID, or credentials.
Promiscuous reception admits management and data frames on the configured
primary channel, with HT20 and no secondary channel. Wi-Fi settings use RAM;
the application does not initialize, erase, or write NVS. It never calls a
packet transmit API. This is an acquisition experiment, not a guarantee of
RF silence from every SDK/radio implementation.

`main/Kconfig.projbuild` exposes channel (default 6, range 1–11), optional
source MAC, queue depth (default 32), maximum CSI bytes (default 1024), and
header/diagnostic interval (default 5 seconds). A nonempty MAC must have exact
`aa:bb:cc:dd:ee:ff` syntax; malformed configuration leaves the radio uninitialized.
The development default accepts all sources. Keep real captures private and
select one transmitter and compatible PHY group before comparing frames.
Channels, traffic volume, packet modulation, and SDK/hardware behavior can
prevent usable CSI. Zero frames is a failed acquisition check, not an empty-room
observation. This app does not generate traffic to repair that condition.

## Console transport and previous measurements

Version 0.1.2 retains the USB path and adds the standard interrupt-driven UART
driver/VFS path. Both use an 8192-byte TX ring and 256-byte RX ring; the UART
profile uses SDK-selected console pins and explicit 8N1/no-flow-control
configuration. Driver-backed stdio remains blocking, and application TX line
endings remain LF. Host serial/kernel settings are not changed by the build.
Neither profile changes the callback, CSV formatter, queue/drop counters or
raw CSI values. The v0.1.2 short probes received real CSI; they do not establish
sustained reliability or a causal throughput improvement.


The v0.1.0 trial imported 2202 real CSI frames in 30 seconds with zero malformed
rows, but its observed 20-second diagnostic interval had 1739 new candidates,
1516 emitted records and 223 queue drops (about 12.8% of candidates). Those are
acquisition/transport observations, not sensing performance.

Version 0.1.1 installs Espressif's USB Serial/JTAG interrupt-driven driver with
an 8192-byte TX ring and 256-byte RX ring, then selects the driver-backed VFS
before starting the exporter. Line endings remain LF. This replaces the SDK's
default busy-waiting VFS writer. The receive queue default rises from 8 to 32
complete records, adding about 25 KiB of bounded buffering at the default payload
size. The hypothesis is that interrupt-driven USB draining and extra burst
capacity reduce exporter stalls and record drops while the host is reading.

The CSI payload, CSV columns, sequence/counter rules and nonblocking callback
are unchanged. No deliberate decimation or drop-counter reset is introduced.
The exporter and ordinary logging can block when the host is not draining USB;
larger bounded buffers cannot cure sustained overload or a disconnected host.
Repeat the same bounded 30-second capture and compare candidate/emitted/drop
deltas during the observed host-connected interval, valid/malformed rows and
source/PHY grouping. Changed traffic can confound a comparison. The new build
and serialization check establish compatibility, not a measured improvement.

The 2026-12-14 v0.1.1 repeat captured 2250 real frames in 30.033 seconds with
zero malformed rows and 18 source/PHY groups. Six regular diagnostics span
25.070 seconds: candidate delta 2092, emitted delta 1821, queue-drop delta 240
(11.47%), output-error delta zero, and queued records rising from zero to 31.
One initially buffered boot diagnostic was excluded because its 45-second gap
predated the host-connected observation window. Ambient traffic was uncontrolled;
this comparison with v0.1.0's 12.82% interval does not establish an improvement.
The PHY boot log reported uninitialized NVS while loading calibration data;
CSI reception subsequently ran, but that startup diagnostic remains unresolved.
Private evidence is under ignored `data/bench-original-csi-v0.1.1-20261214/`
and `data/provisioning/bench-esp32s3-v0.1.1-20261214/`.

A later 30-second experiment used the existing source-MAC setting to select
one channel-6 AP privately matched to 1188 frames in the preceding capture
(cached signal 94). This was intended per-link source selection, with identical
v0.1.1 application code; generated SDK configurations differed only in
`CONFIG_CSI_LAB_SOURCE_MAC`. The filtered capture lasted 30.035 seconds and
contained 1232 valid real frames, all from that AP, plus one malformed CSV row
and seven source/PHY groups. One AP still requires PHY-specific grouping.

Six regular diagnostics over 25.070 seconds reported deltas of 2191 candidates,
1110 explicitly filtered candidates, zero invalid/oversized records, 1066 emitted
records and 14 queue drops, with queued records rising from two to three and
zero output errors. The selected-source denominator is
`2191 - 1110 - 0 - 0 = 1081`; drops were 14/1081 (1.30%). The initially buffered
boot diagnostic was excluded. Source selection reduced exported load but did
not establish lossless transport or prove the buffering hypothesis/general
capacity. The malformed row was internal to the capture, not its final boundary;
it contained two CSI record markers and failed CSV parsing. Its cause and the
PHY NVS warning remain unresolved. No additional optimization or sensing claim
follows from this short ambient-traffic observation.

The source identity/defaults, build and capture evidence remain private under
ignored `data/provisioning/bench-esp32s3-v0.1.1-filtered-20261214/`,
`data/bench-original-csi-v0.1.1-filtered-20261214/` and
`/home/coding/scratch/csi-lab-firmware-build-v0.1.1-filtered/`. Both prior
all-source captures are preserved; that trial left Bench running filtered v0.1.1.
The later source-preserving v0.1.3 write passed all three device hash checks, but
its initial capture was empty. A separate vendor full-watchdog-reset and native
USB setup then recovered 424 valid frames in ten seconds, with one internal
malformed row; sustained framing is still unverified. Follow
the [latest rollout record](../docs/remote-usb.md#latest-v013-rollout-and-controller-checks)
for the separate recovery diagnostic.

## Exporter scheduling correction in v0.1.3

The Pi v0.1.2 capture contains four task-watchdog reports: IDLE1 did not run
in time while CPU1 was executing `csi_export`. Each report interrupted a CSV
record through the SDK's early/ROM logging path. Concatenating each retained
prefix with its later numeric suffix after the diagnostic block reconstructs
the complete declared record (384, 256, 128 and 256 bytes) and passes the
existing parser. These four errors are diagnostic interleaving, rather than
proof of missing suffix bytes. The original raw capture remains unchanged.
The backtraces map into `emit_record` / `fwrite` / the per-byte UART VFS and
ring-buffer write path in the corresponding v0.1.2 ELF.

Version 0.1.3 calls `vTaskDelay(1)` after each eight dequeued records, counting
output failures too. This gives lower-priority idle work one actual scheduler
tick during a continuously ready export backlog. At the configured 100 Hz,
that tick is 10 ms; `pdMS_TO_TICKS(1)` could be zero and `taskYIELD()` would
not guarantee execution of the idle task. The SDK watchdog stays enabled with
its existing 5-second timeout and both idle-task checks. No samples are
intentionally discarded, and the callback, CSV representation and cumulative
counters are unchanged. Extra scheduling time can increase queue drops under
overload. A single 60-second Pi repeat recorded 1,899 valid frames, no watchdog
events and no internal malformed rows; startup UTF-8 noise and a final partial
row remain rejected. The ordinary 55.30-second interval had 1,928 queue drops
out of 3,715 candidates (51.90%). This supports the bounded watchdog correction,
not reliable throughput; traffic/PHY differences prevent a causal capacity
comparison. It does not repair the
separate Lenovo startup-adjacent malformed row or prove lossless USB transport.

The pinned standard SDK references are
[`task_wdt.c`](https://github.com/espressif/esp-idf/blob/296b6eab9445fd720e71aecab961e2d3fbca9944/components/esp_system/task_wdt/task_wdt.c#L473)
(ISR diagnostics),
[`esp_log.h`](https://github.com/espressif/esp-idf/blob/296b6eab9445fd720e71aecab961e2d3fbca9944/components/log/include/esp_log.h#L99)
(early logging calls `esp_rom_printf`), and
[`uart_vfs.c`](https://github.com/espressif/esp-idf/blob/296b6eab9445fd720e71aecab961e2d3fbca9944/components/esp_driver_uart/src/uart_vfs.c#L197)
(driver-backed character writes and VFS return count). A full `fwrite` count
is not an end-to-end record integrity acknowledgement.

## Export contract and bounded work

The Wi-Fi task callback counts candidates before filtering, validates pointers
and length, copies metadata and raw signed bytes, and attempts a nonblocking
FreeRTOS queue send. It never formats output, allocates memory, logs, or waits
for queue space. A lower-priority task formats complete CSV rows. Records above
the configured maximum are dropped whole rather than truncated. The vendor
ESP32-S3 table lists a maximum of 612 bytes; 1024 leaves bounded headroom.

Each accepted row is `CSI_DATA` with the host importer's column order:

```text
type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,secondary_channel,local_timestamp,ant,sig_len,rx_state,len,first_word,data
```

The quoted `data` field contains a bracketed, comma-separated signed integer
array in the SDK's original Imaginary/Real order. `len` remains the original
byte count; `first_word` carries `first_word_invalid` without removing the
invalid first four bytes. Host preprocessing must honor that flag. There is
no averaging, LTF merging, CSI channel filtering, or manual scaling. The raw
receive metadata travels with the record, including the device-local timestamp.

The header repeats every configured interval, including while idle, so capture
can start after boot. Ordinary `csi_lab` log lines report cumulative candidate,
filtered, invalid, oversized, queue-drop, output-error and emitted counts.
The 32-bit record ID counts all callbacks, including rejected/dropped records,
so gaps require diagnostics rather than assuming RF packet loss alone. IDs and
driver timestamps wrap and reset on reboot; neither is a globally synchronized
packet ID. Periodic diagnostics are snapshots, not a transactional accounting
identity. Console output can stall or lose data; bounded queue drops remain visible
when diagnostics resume. There is no acknowledgement/retransmission protocol.

## Reproducible build without flashing

Verified SDK container (Linux amd64):

```text
espressif/idf:v5.4.4
espressif/idf@sha256:9ce51d4ace496845678065dc86f8e55fb9c25fc9f01f45597042afa7ed546926
```

Run on codinghome from `/home/coding/csi-lab`. Source is mounted read-only.
Generated sdkconfig, tools home and build output use a task-specific container
temporary directory, then are exported into host scratch. The container has no
serial device mounts and no network during compilation. Compilation runs with
the numeric host UID/GID. Rootless Docker remaps those IDs, so `docker cp` exports
the result with the invoking host user's ownership rather than using a writable
host bind mount. The named stopped container is removed after export.

```bash
set -e
# Run one profile at a time on codinghome. Neither command flashes.
profile=esp32s3-usb
chip=esp32s3
# For classic ESP32 instead: profile=esp32-uart; chip=esp32
out="/home/coding/scratch/csi-lab-firmware-build-v0.1.3-$chip"
container="csi-lab-firmware-v013-$chip"
mkdir -p "$out"
docker run --name "$container" --network none \
  --cpus 4 --memory 6g --pids-limit 512 \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp/csi-lab-firmware-build/home \
  -e IDF_CCACHE_ENABLE=0 -e IDF_COMPONENT_MANAGER=0 \
  -e CSI_BUILD_TARGET="$chip" -e CSI_BUILD_PROFILE="$profile" \
  -v /home/coding/csi-lab/firmware:/project:ro \
  -w /project \
  espressif/idf@sha256:9ce51d4ace496845678065dc86f8e55fb9c25fc9f01f45597042afa7ed546926 \
  bash -c 'set -e
    mkdir -p "$HOME"
    idf.py --version
    xtensa-esp-elf-gcc --version
    git -C /opt/esp/idf rev-parse HEAD
    idf.py -B /tmp/csi-lab-firmware-build/build -D IDF_TARGET="$CSI_BUILD_TARGET" \
      -D SDKCONFIG=/tmp/csi-lab-firmware-build/sdkconfig \
      -D "SDKCONFIG_DEFAULTS=/project/sdkconfig.defaults;/project/config/$CSI_BUILD_PROFILE.defaults" \
      reconfigure
    cmake --build /tmp/csi-lab-firmware-build/build -- -j4' \
  > "$out/build.log" 2>&1
# Check docker run's exit status before accepting build evidence.
docker cp "$container":/tmp/csi-lab-firmware-build/. "$out/"
docker rm "$container"
```

For a different channel/source, create an untracked defaults overlay in scratch
and mount it read-only at `/session.defaults`, then pass
`-D SDKCONFIG_DEFAULTS='/project/sdkconfig.defaults;/project/config/esp32s3-usb.defaults;/session.defaults'`
(or the ESP32 UART profile)
on the first configure into a fresh build/config path. Existing sdkconfig values
take precedence over defaults. Keep real source MACs in private session metadata,
not committed defaults. Record the generated sdkconfig hash for each build.

Host output paths:

- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/sdkconfig`
- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/build/csi_lab_acquire.bin`
- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/build/csi_lab_acquire.elf`
- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/build/bootloader/bootloader.bin`
- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/build/partition_table/partition-table.bin`
- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/build/flasher_args.json`
- `/home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/build.log`

The 2026-12-14 v0.1.2 builds use DIO / 4 MB flash. Generated image offsets
must be read from that target's `build/flasher_args.json`:

| Target | Bootloader | Partition table | Application | Flash frequency |
| --- | --- | --- | --- | --- |
| ESP32 | `0x1000` | `0x8000` | `0x10000` | 40 MHz |
| ESP32-S3 | `0x0` | `0x8000` | `0x10000` | 80 MHz |

Each target scratch directory contains `manifest.json`: schema/config version,
SDK image digest/commit, final source SHA-256 values, effective console settings,
generated sdkconfig SHA-256, three image offsets/sizes/hashes, and actual build
logs/status. The ESP32 initial default-console build compiled at 115200 because
of the SDK choice constraint; it is retained under the separate
`csi-lab-firmware-build-v0.1.2-esp32-initial-115200` directory and is not the
460800 artifact. The first S3 dependency-discovery failure is retained as
`build-initial-dependency-failure.log`; final evidence names successful logs.
Builds and synthetic serialization checks do not establish acquisition quality,
and do not resolve the prior queue drops, joined malformed row or PHY NVS log.

Review generated flash offsets/configuration and preserve the private full-flash
recovery backup before a separately authorized hardware provisioning step.
The build command does not flash, open a serial device, or change bench services.

## API provenance

No application examples or other projects were used as implementation templates.
The SDK remains a standard dependency rather than vendored application code.

- [ESP-IDF v5.4.4 ESP32-S3 Wi-Fi APIs](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32s3/api-reference/network/esp_wifi.html): initialization, station mode, channel/bandwidth, promiscuous filters, CSI registration/configuration/enabling, receive types.
- [ESP32-S3 CSI driver documentation](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32s3/api-guides/wifi.html#wi-fi-channel-state-information): callback lifetime, task/queue guidance, byte order, lengths and invalid word.
- [Native USB Serial/JTAG console](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32s3/api-guides/usb-serial-jtag-console.html): console selection and buffering/sleep limitations.
- [ESP-IDF v5.4.4 UART APIs](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32/api-reference/peripherals/uart.html) and pinned SDK public headers `components/esp_driver_uart/include/driver/uart.h` / `uart_vfs.h`: driver install, ring limits, 8N1 configuration, baud readback, LF endings and driver-backed blocking VFS.
- SDK v5.4.4 API headers `components/esp_driver_usb_serial_jtag/include/driver/usb_serial_jtag.h` and `usb_serial_jtag_vfs.h`: driver buffer configuration, installation, line endings and driver-backed blocking VFS. Inspected in the pinned standard SDK image; no application examples inspected.

Build evidence and artifact hashes belong with the outcome/session record.
The v0.1.2 SDK builds succeeded on 2026-12-14 using ESP-IDF commit
`296b6eab9445fd720e71aecab961e2d3fbca9944` and GCC 14.2.0
(`esp-14.2.0_20260121`). To check the serial contract without an SDK or board:

```bash
python3 firmware/tests/check_protocol.py
python3 firmware/tests/check_export_scheduling.py
```

This requires Python 3.11+ and `cc`. It extracts the production C header,
record and formatter, substitutes a host metadata container, compiles with
warnings as errors, and feeds the actual emitted synthetic CSV to `CSIParser`.
It checks every metadata column, full signed byte values at the maximum payload,
a short record, invalid-word handling and Imaginary/Real order. Use
`--output-dir /home/coding/scratch/csi-lab-firmware-build-v0.1.3-<chip>/protocol-test` to retain
the synthetic harness/output. The separate SDK build verifies real field types;
this host check does not test the callback, queue, USB driver or radio.

Sustained capture, record integrity, recovery and controlled sensing still require
acceptance testing beyond these short hardware probes.

The scheduling check compiles the production exporter against a continuously
ready synthetic queue and injected output failures at both scheduling
boundaries. It verifies a one-tick pause at records 8 and 16, including those
failures. This checks control flow; SDK compilation verifies the real API, and
only hardware capture can verify watchdog health and acquisition behavior.
