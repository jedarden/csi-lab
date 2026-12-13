# CSI Lab

Reproducible ESP32 Wi-Fi CSI experiments for motion, body orientation, and eventually
enrolled-person recognition. Start with one receiver and an access point, measure
what works in the room, then add spatially separated receivers.

**Status:** project bootstrap. The capture and quality tools run on synthetic logs;
presence, orientation, identity, and localization have not been validated on hardware.
This repository does not contain a trained sensing model or new ESP32 firmware.

## Try it without hardware

Python 3.11+; the file-input workflow needs no third-party packages. From the repository:

```bash
python3 -m unittest discover -s tests -v
python3 -m csi_lab capture --input examples/synthetic.csv --output data/demo --node rx-01 --label empty --session demo --synthetic
python3 -m csi_lab summarize data/demo
```

Capture directories are exclusive: choose another output directory for another run.
The synthetic fixture exercises ingestion; its numbers do not measure sensing accuracy.
Raw logs, normalized frames, metadata, and summaries belong in ignored `data/`.

## Project approach

- Use [Espressif ESP-CSI](https://github.com/espressif/esp-csi) as the initial source
  of header-based CSV serial logs. Its router receiver example works with one board
  and an ordinary access point; router compatibility and placement need testing.
- Keep original CSI samples and metadata, flag malformed records, and inspect capture
  quality before using data for any classifier. Amplitudes omit the first four values
  when the firmware flags `first_word_invalid`; raw data stays intact.
- Train and evaluate across separate recording sessions. A split of neighboring
  frames from one recording is not evidence that orientation generalizes.
- Add receivers in different positions when the first link is repeatable. USB-over-LAN
  preserves bench's ability to flash and recover remote boards; it does not itself add
  RF measurements or synchronize the radios.

## Existing work to reuse

[Spaxel](https://git.ardenone.com/jedarden/spaxel) already has ESP32 firmware, network
streaming, recording, and a localization stack. This project focuses on labeled
experiments and evidence for orientation/identity, rather than copying that system.
Spaxel binary recordings need a future explicit adapter; they are not ESP-CSI CSV.
Its simulator results do not establish physical accuracy for this project.

## Documentation

- [Application plan and implementation status](docs/plan/plan.md)
- [Design decisions and experiment notes](docs/notes/README.md)
- [Research sources and reuse boundaries](docs/research/README.md)

Operational guides:

- [Bench setup and current capability assessment](docs/bench.md)
- [Capture format and serial usage](docs/capture.md)
- [Experiment protocol and acceptance gates](docs/experiments.md)
- [Remote USB and multi-node hardware plan](docs/remote-usb.md)

## Development and hosting

```bash
git clone https://git.ardenone.com/jedarden/csi-lab.git
cd csi-lab
python3 -m unittest discover -s tests -v
```

The [Forgejo repository](https://git.ardenone.com/jedarden/csi-lab) is the source
of truth and is marked public, although the Forgejo instance currently requires
sign-in for browsing and Git access. The public [GitHub mirror](https://github.com/jedarden/csi-lab)
is anonymously readable and receives server-side updates.
Push only to `origin` on Forgejo. Work is tracked using `bead` (bead-rs), with durable
checkpoints in `.beads/checkpoint/`. See [AGENTS.md](AGENTS.md) for project guidance.

MIT licensed. Commit only synthetic fixtures; real captures and participant labels
stay local by default.
