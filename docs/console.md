# Live console and labeling

A local web page that shows each node's live radio-channel traces and records what
you report about each room. **It is not a person detector.** Every node's person
presence stays `unknown`, and no position, silhouette or coordinate is drawn.

## Open it

On codinghome, from the repository:

```bash
python3 -m csi_lab.console serve --tailnet
```

It prints the address to open, normally `http://codinghome.<your-tailnet>.ts.net:8790/`
(the short name `http://codinghome:8790/` also works with MagicDNS).
`--tailnet` adds the tailnet address to loopback; nothing is bound to the public
interface and no DNS, tunnel or host setting changes, so the page is not on the
public internet. There is no password. A tailnet caller must be a device signed
in as a listed user (checked with `tailscale whois`; tagged machines are refused):
put `"tailnet_users": ["you@example.com"]` in `data/console/nodes.json` or pass
`--allow-user`. Processes on codinghome itself are trusted. Pages from other sites
are refused (Host and Origin checks plus a required request header).

To keep it running after the terminal closes, as a transient user unit that does
not survive a reboot:

```bash
systemd-run --user --unit=csi-lab-console --working-directory="$PWD" \
  --property=KillMode=mixed --property=TimeoutStopSec=45 --property=UMask=0077 \
  --setenv=PATH="$PATH" "$(command -v python3)" -u -m csi_lab.console serve --tailnet
systemctl --user status csi-lab-console
systemctl --user stop csi-lab-console      # stops captures cleanly first
```

Useful options: `--allow-user LOGIN`, `--autostart NODE_ID`, `--minutes 60` (capture limit per Start),
`--segment-seconds 300`, `--min-free-gb 5`, `--port`, `--data`, `--config`,
`--intake FILE`.

Without hardware:

```bash
python3 -m csi_lab.console serve --demo --data data/console-demo     # SYNTHETIC nodes
python3 -m csi_lab.console serve --data data/console-replay --replay past=data/some-capture
```

A replay shows recorded frames at their recorded pace (`--replay-speed` changes
it) and cannot be labeled. The pace comes from ingestion times, so a capture
imported from a file or a finished log replays almost at once. Only one console
can own a data directory.

## Nodes

Copy `examples/console-nodes.example.json` to `data/console/nodes.json` (ignored by
git; device serial numbers are private). Each real node is captured by
[`tools/remote_capture.py`](remote-capture.md) with its ownership guard, raw
retention and transport record; use an exact `/dev/serial/by-id/` entry. Set
`room` to a name you recognise. Transports are `ssh`, `synthetic` and `replay`.

## Version

The page header shows the console's version (`v0.3.0`), the semver from
`pyproject.toml`. Quote it when reporting a problem. Page files are read when the
console starts, so restart it after updating the checkout.

## Guided use

1. **Start all boards** records every board at once into one session. **Start
   capture** on a card records just that board. Either runs in 300-second segments
   until you stop it or the time limit passes, with a gap of a few seconds between
   segments.
2. Wait for **Streaming**. A node with no frame for five seconds shows **STALE**
   and drops its current values. Three attempts without frames stop as **Failed**
   with the transport's error.
3. On the **timeline** each room has its own controls and one row per state:
   seated, standing, still, moving, empty, unknown. A bar's row says which state
   it is. Press **what is true now**; room empty needs a ticked confirmation that
   no person or pet is there. A new report ends the previous one in that room.
   **End label** when it stops being true. Reports are not ended for you.
4. **Drag across a past stretch** to report it afterwards, or use **Mark past
   time…**. It is recorded as marked afterwards, and cannot overlap or replace an
   existing report. Each board's signal sits under the rows on the same time
   axis, tinted where something was reported, for up to 30 minutes.
5. Fix mistakes: **click a bar** to correct or void it (or use the table), or
   **Undo** the latest change. All of it stays in the log. After 60 seconds Undo
   no longer reopens a report, because that would claim all the time since; use
   Correct.
6. **Stop all boards** (or **Stop capture** on one card), choose the session,
   **Export**. Stopping a capture does not end an open report; press **End label**.

A report covers **every board with the same `room`** in the node configuration:
each gets its own label, and correcting, voiding, ending or undoing one applies
to all. Boards with no room name are reported separately. Each card's **Signal
details** holds that board's full traces.

An earlier statement imported with `--intake` appears as *Waiting for your
confirmation*. Confirming starts a label at that moment; nothing earlier is
filled in.

Time without a report is **unlabeled**, never empty.

## What the traces are

Each two-second window uses the dominant source/PHY group and the definitions of
[`csi_lab.presence`](presence.md): log amplitude per subcarrier index.

| Track | Meaning |
| --- | --- |
| Operator report | What you said, in orange. Not derived from the signal |
| Channel activity | Median within-window variation (unscaled MAD) |
| Channel change | Median shift from the same group's previous window |
| Signal level | Median log amplitude |
| Frames per second | Valid frames received |
| Signal by subcarrier index | Window median per index; index is not a frequency map |

A gap means no frames, or too few in one group (under 5, or a pause over 1 s).
Slow links show many gaps. Motion, people, fans, interference, traffic and gain
can all move these traces. Queue drops come from the firmware's five-second
counter reports; parse rejects include the usual partial first line of a segment.

## Private data and export

Everything is under `data/console/` (ignored, private permissions):

| Path | Content |
| --- | --- |
| `labels.jsonl` | Append-only actions with before/after records |
| `sessions/rec-*/NODE/seg-NNNN/` | Unmodified `remote_capture.py` envelopes |
| `exports/exp-*/` | `manifest.json` and labeled slices |

A recording session starts when a capture starts while none is running. Export
(button, or `python3 -m csi_lab.console export --session rec-...`) trims **5
seconds from both ends** of every ended label and copies the matching frame rows
unchanged into a slice that `csi_lab.presence extract` reads. It lists what it
left out: open, voided, shorter than the margins, or in a segment that had not
completed. The manifest carries label provenance, the audit actions and the
clock statement. Original captures are never modified.

Both label and frame times are codinghome UTC. A label time is when your click
arrived, not when the room changed; a frame time is host ingestion after USB and
SSH, not radio reception. The margin is a declared allowance, not a measured
error bound. Slices keep the recording session ID: keep all slices of one session
in the same calibration or held-out split. `presence fit` still needs your own
[empty declarations](presence.md#commands-and-calibration-boundary).

## Overnight background

`tools/night_baseline.py start` asks the running console to capture every board;
`report` measures how far each board's average signal pattern moved between
10-minute blocks and against earlier nights, and writes it to
`data/console/night/`. It writes no labels: a quiet window is not a verified
empty room. To run both nightly on the console host (lost on reboot):

```bash
for job in "start 03:00" "report 05:05"; do set -- $job
  systemd-run --user --unit=csi-night-$1 --working-directory="$PWD" --property=UMask=0077 \
    --on-calendar="*-*-* $2:00 America/New_York" "$(command -v python3)" tools/night_baseline.py $1
done
systemctl --user stop csi-night-start.timer csi-night-report.timer   # to turn it off
```

`tools/compact_captures.py` gzips finished segments in place (about 7x smaller;
a night drops from 3.4 GB to roughly 0.5 GB). It replaces a file only after its
compressed copy decompresses to identical bytes, skips segments still being
written, and every reader (`csi_lab/storage.py`) takes either form and hashes
the uncompressed bytes, so recorded checksums stay valid. Run it daily after the
report. The same run keeps free space up on its own: below 12 GB it deletes the
oldest nightly recordings until 16 GB is free, never the newest seven nights,
never a night an operator label overlaps or an export or calibration names, and
never a manual recording. A deleted night keeps its night record, drift report and
a `pruned.json` saying why. `--dry-run` shows what it would do, `--no-prune`
compresses only.

```bash
systemd-run --user --unit=csi-night-compact --working-directory="$PWD" --property=UMask=0077 \
  --on-calendar="*-*-* 05:30:00 America/New_York" "$(command -v python3)" tools/compact_captures.py
```

The console must be running with `--minutes` of at least 120, and it stops
captures when disk space falls to its free-space floor.

## Detected activity (3D particle view)

The **Detected activity** panel draws what the boards' radio channels are doing, live or
from a finished recording. Each board is an emitter inside a box for its room. The more its
channel changes beyond that board's own normal, the more particles it throws. The scene turns
(drag, or arrow keys) and zooms (scroll). An orange room outline is what *you* reported, kept
visually apart from the blue algorithm activity.

What it is, and is not:

- **Not a position.** The room boxes and board spots are a schematic, not measured. A particle's
  place inside its room is decoration: the data has no position. Nothing here says anyone is
  present. The page says this beside the scene.
- **The score** is the board's temporal variability, minus that board's own median, in units of
  its own spread (a robust z-score). Live uses the board's previous ten minutes, excluding the
  newest thirty seconds, so it needs about a minute to learn its normal. A stored session uses its
  own whole recording as normal.
- **Stored sessions** are scored per receiver/transmitter link, then a board's score is the median
  over the links it hears, so one transmitter changing by itself does not move a board that hears
  three or more. With two links the median is their average, and with one it is that link: the
  readout says how many transmitters a score spans. Times are anchored to the segment's last frame,
  because a board can hand over several seconds of older frames when a segment opens.
- "Normal", "above normal" (score 2 or more) and "well above normal" (4 or more) are display words
  for the score, not a detector threshold.
- Replays are prepared in the background the first time (a two-hour night takes a few minutes) and
  cached under `data/console/activity/`, which is private and never committed.

Real placement needs measured board and transmitter positions and a localisation method tested against
known positions; the view does not claim it.

## Tests

```bash
python3 -m unittest discover -s tests -v
npm install --prefix /path/to/scratch playwright-core@1.59.1
PLAYWRIGHT_CORE=/path/to/scratch/node_modules/playwright-core node tests/ui/check_console.mjs
```

The browser check runs the real server with synthetic nodes in the managed
Playwright browser on Bench (loopback exposed to it) and verifies the Agentation
toolbar mounts, labeling, correction, undo, export, replay, stale and disconnect
states. Synthetic results show software behavior, not sensing accuracy.

## Limits

- No calibrated model, person/pet classification, position or 3D view.
- The Agentation toolbar loads from `esm.sh`; without internet in the browser the
  console still works and the toolbar is absent. Over plain HTTP the browser may
  refuse the toolbar's clipboard copy.
- Nodes are independent rooms and radios. A shared time axis is not radio
  synchronization.
- A busy node's captures grow by about 0.6 GB per hour (measured on Bench at
  40 frames per second). Nothing is deleted automatically.
- A console that is killed rather than stopped can leave the current segment
  running until its own time limit.
