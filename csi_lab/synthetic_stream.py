"""SYNTHETIC serial-like CSI text for trying the console without hardware.

The numbers are generated. They carry no information about any room, person,
detector or hardware, and every capture made from them is marked synthetic.
"""

from __future__ import annotations

import argparse
import math
import sys
import time

from .parser import LEGACY_HEADER


def row(index: int, stamp_us: int, elapsed: float) -> str:
    values = []
    for pair in range(64):
        wobble = 1 + 0.15 * math.sin(elapsed / 3 + pair / 9) + 0.05 * math.sin(index * 1.7 + pair)
        amplitude = (12 + 8 * math.sin(pair / 10)) * wobble
        values += [round(amplitude * 0.6), round(amplitude * 0.8)]
    source = dict.fromkeys(LEGACY_HEADER, "0")
    source.update(type="CSI_DATA", id=str(index), mac="02:00:00:00:00:01", rssi="-45", rate="11",
                  channel="6", local_timestamp=str(stamp_us % 2**32), sig_len="200",
                  len=str(len(values)), data='"[' + ",".join(map(str, values)) + ']"')
    return ",".join(source[key] for key in LEGACY_HEADER)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--rate", type=float, default=20, help="synthetic frames per second")
    parser.add_argument("--silence-after", type=float, help="stop emitting after N seconds (stale test)")
    args = parser.parse_args(argv)
    started = time.monotonic()
    index = 0
    try:
        print(",".join(LEGACY_HEADER), flush=True)
        while (elapsed := time.monotonic() - started) < args.duration:
            if args.silence_after is None or elapsed < args.silence_after:
                print(row(index, 1_000_000 + int(elapsed * 1e6), elapsed), flush=True)
                if index % int(max(1, args.rate * 5)) == 0:
                    print(f"I ({int(elapsed * 1000)}) csi_lab: candidates={index} emitted={index} "
                          "filtered=0 invalid=0 oversized=0 queue_drops=0 output_errors=0 queued=0",
                          flush=True)
                index += 1
            time.sleep(1 / args.rate)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
