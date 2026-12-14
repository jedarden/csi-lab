#!/usr/bin/env python3
"""Compile the production C emitter and feed synthetic output to CSIParser.

This checks serialization, not the SDK ABI, radio, queue or physical sensing.
The separate ESP-IDF build checks the actual ESP32-S3 metadata field types.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from csi_lab.parser import CSIParser  # noqa: E402


def check(work: Path) -> None:
    source = (REPO / "firmware/main/acquire.c").read_text()
    emitter = source[source.index("static bool emit_record("):
                     source.index("\nstatic void export_records(")]
    record = source[source.index("typedef struct {"):
                    source.index("} csi_record_t;") + len("} csi_record_t;")]
    header = source[source.index("static const char *HEADER ="):
                    source.index("\n\ntypedef struct")]
    # Only the SDK metadata container is substituted. Compile the exact production
    # record, header and formatter, so this catches JSON/CSV or column-order bugs.
    fields = sorted(set(re.findall(r"rx->([a-z_]+)", emitter)))
    rx = {"rssi": -42, "rate": 11, "sig_mode": 1, "mcs": 7, "cwb": 1,
          "smoothing": 1, "not_sounding": 0, "aggregation": 1, "stbc": 1,
          "fec_coding": 1, "sgi": 1, "noise_floor": -96, "ampdu_cnt": 3,
          "channel": 6, "secondary_channel": 0, "timestamp": 4294967290,
          "ant": 0, "sig_len": 1200, "rx_state": 0}
    assert set(fields) == set(rx), "Update synthetic metadata for changed SDK fields"
    stub = "typedef struct { " + "".join(
        ("uint32_t" if name == "timestamp" else "int") + " " + name + ";"
        for name in fields) + " } wifi_pkt_rx_ctrl_t;\n"
    prelude = ("#include <stdint.h>\n#include <inttypes.h>\n"
               "#include <stdbool.h>\n#include <stdio.h>\n"
               "#define CONFIG_CSI_LAB_MAX_BYTES 1024\n")
    initializer = ",".join(f".{name}={value}u" if name == "timestamp"
                           else f".{name}={value}" for name, value in rx.items())
    main = """
int main(void) {
 puts(HEADER);
 csi_record_t r={.id=4294967294u, .len=1024, .first_word_invalid=true,
                .mac={2,0,0,0,0,1}, .rx={RX_INITIALIZER}};
 for (int i=0;i<1024;++i) r.samples[i]=(int8_t)(i%256-128);
 if(!emit_record(&r)) return 1;
 r.id=4294967295u;r.len=4;r.first_word_invalid=false;
 if(!emit_record(&r)) return 2;
 return 0;
}
""".replace("RX_INITIALIZER", initializer)
    harness = work / "emitter-harness.c"
    harness.write_text(prelude + stub + header + "\n" + record + "\n" + emitter + main)
    executable = work / "emitter-harness"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(harness),
                    "-o", str(executable)], check=True)
    output = subprocess.run([str(executable)], check=True, capture_output=True,
                            text=True).stdout
    (work / "emitter-synthetic.csv").write_text(output)
    parser = CSIParser()
    results = [parser.parse(line) for line in output.splitlines()]
    assert [r.kind for r in results] == ["header", "frame", "frame"], results
    a, b = results[1].frame, results[2].frame
    assert a is not None and b is not None
    assert a["csi"] == [i % 256 - 128 for i in range(1024)]
    assert b["csi"] == [-128, -127, -126, -125]
    assert a["first_word_invalid"] is True and b["first_word_invalid"] is False
    assert len(a["amplitude"]) == 510 and len(b["amplitude"]) == 2
    for frame, sequence, length, flag in [(a, 4294967294, 1024, 1),
                                          (b, 4294967295, 4, 0)]:
        assert frame["csi_order"] == "imaginary,real"
        assert frame["device_timestamp_us"] == rx["timestamp"]
        expected = {name: str(value) for name, value in rx.items()}
        expected["bandwidth"] = expected.pop("cwb")
        expected["local_timestamp"] = expected.pop("timestamp")
        expected.update(type="CSI_DATA", id=str(sequence), mac="02:00:00:00:00:01",
                        len=str(length), first_word=str(flag))
        actual = {name: value for name, value in frame["source"].items() if name != "data"}
        assert actual == expected, (actual, expected)
    print("PASS: actual C emitter → CSIParser; synthetic 1024/4-byte frames, "
          "all metadata, signed bytes, invalid flags and Imaginary/Real order")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        help="Keep synthetic harness/output here; default uses task temporary files")
    args = parser.parse_args()
    if args.output_dir is not None:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        check(args.output_dir.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="csi-lab-emitter-") as temporary:
            check(Path(temporary))


if __name__ == "__main__":
    main()
