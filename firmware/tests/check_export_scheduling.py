#!/usr/bin/env python3
"""Exercise the production exporter under a continuously ready synthetic queue.

This verifies the scheduling bound, including output failures, without claiming
that a host stub measures hardware scheduling, watchdog health or throughput.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import tempfile

REPO = Path(__file__).resolve().parents[2]


def check(work: Path) -> None:
    source = (REPO / "firmware/main/acquire.c").read_text()
    exporter = source[source.index("static void export_records("):
                      source.index("\nvoid app_main(")]
    prelude = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <setjmp.h>
#include <stdio.h>
#define CONFIG_CSI_LAB_STATUS_SECONDS 5
#define pdTRUE 1
#define pdMS_TO_TICKS(ms) ((ms) / 10)
#define ESP_LOGI(...) ((void)0)
typedef unsigned csi_record_t;
static const char *HEADER = "synthetic scheduling check";
static int records;
static jmp_buf completed;
static unsigned received, attempted, delays;
static int64_t esp_timer_get_time(void) { return 1; }
static int xQueueReceive(int queue, csi_record_t *record, unsigned timeout) {
    (void)queue;
    assert(timeout > 0);
    if (received == 17) longjmp(completed, 1);
    *record = ++received;
    return pdTRUE;
}
static bool emit_record(const csi_record_t *record) {
    assert(*record == ++attempted);
    /* Fail exactly at both scheduling boundaries. Failures must still count
     * as processed records and leave room for the lower-priority idle task. */
    return attempted % 8 != 0;
}
static void vTaskDelay(unsigned ticks) {
    assert(ticks == 1); /* A real tick, not a millisecond rounded to zero. */
    assert(attempted == 8 * ++delays);
}
"""
    main = r"""
int main(void) {
    if (setjmp(completed) == 0) export_records(NULL);
    assert(received == 17 && attempted == 17 && delays == 2);
    return 0;
}
"""
    harness = work / "export-scheduling-harness.c"
    harness.write_text(prelude + exporter + main)
    executable = work / "export-scheduling-harness"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    str(harness), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True, capture_output=True, text=True)
    print("PASS: actual C exporter pauses one tick after each eight dequeued "
          "records, including failed writes; synthetic continuously ready queue")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.output_dir is not None:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        check(args.output_dir.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="csi-lab-scheduling-") as temporary:
            check(Path(temporary))


if __name__ == "__main__":
    main()
