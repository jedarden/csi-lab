import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from csi_lab.parser import CSIParser, LEGACY_HEADER
from csi_lab.quality import amplitude_summary, counter_summary, summarize, timing_summary


ROOT = Path(__file__).resolve().parents[1]


def csv_line(values):
    destination = io.StringIO()
    csv.writer(destination).writerow(values)
    return destination.getvalue()


def row(**overrides):
    source = dict(zip(LEGACY_HEADER, ["CSI_DATA", "7", "02:00:00:00:00:01", "-45", "11",
                                   "1", "0", "0", "0", "0", "0", "0", "0", "0", "-96",
                                   "0", "6", "0", "1000000", "0", "200", "0", "8", "0",
                                   "[3,4,5,12,8,15,7,24]"]))
    source.update(overrides)
    return csv_line(list(source.values()))


class ParserTests(unittest.TestCase):
    def test_legacy_preserves_imag_real_samples_and_amplitude(self):
        result = CSIParser().parse(row())
        self.assertEqual(result.kind, "frame")
        self.assertEqual(result.frame["csi"], [3, 4, 5, 12, 8, 15, 7, 24])
        self.assertEqual(result.frame["amplitude"], [5, 13, 17, 25])
        self.assertEqual(result.frame["source"]["rssi"], "-45")
        self.assertEqual(result.frame["csi_order"], "imaginary,real")

    def test_gain_compensated_signed_int16_samples(self):
        result = CSIParser().parse(row(data="[128,-129,-32768,32767]", len="4"))
        self.assertEqual(result.kind, "frame")
        self.assertEqual(result.frame["csi"], [128, -129, -32768, 32767])
        self.assertAlmostEqual(result.frame["amplitude"][0], (128**2 + 129**2)**0.5)

    def test_header_variants_reordered_columns_and_repetition(self):
        parser = CSIParser()
        header = ["type", "seq", "data", "first_word_invalid", "len", "channel", "mac", "local_timestamp"]
        for _ in range(2):
            self.assertEqual(parser.parse(csv_line(header)).kind, "header")
            result = parser.parse(csv_line(["CSI_DATA", "10", "[99,99,-99,-99,3,4]", "1", "6", "6", "aa", "1"]))
            self.assertEqual(result.kind, "frame")
            self.assertEqual(result.frame["csi"], [99, 99, -99, -99, 3, 4])
            self.assertEqual(result.frame["amplitude"], [5])
            self.assertEqual(result.frame["source"]["seq"], "10")

    def test_rejects_bad_arrays_and_flags(self):
        cases = [("[1,2,3]", "3", "0", "odd_csi_length"),
                 ("[1,2]", "8", "0", "csi_length_mismatch"),
                 ("[1,32768]", "2", "0", "invalid_csi_sample"),
                 ("[-32769,2]", "2", "0", "invalid_csi_sample"),
                 ("[true,2]", "2", "0", "invalid_csi_sample"),
                 ("[1,2]", "2", "yes", "invalid_first_word_flag"),
                 ("[1,2]", "2", "1", "invalid_first_word_length"),
                 ("[]", "0", "0", "empty_or_nonlist_csi")]
        for data, length, flag, error in cases:
            with self.subTest(data=data, flag=flag):
                result = CSIParser().parse(row(data=data, len=length, first_word=flag))
                self.assertEqual((result.kind, result.error), ("malformed", error))
        self.assertEqual(CSIParser().parse('CSI_DATA,"unterminated').kind, "malformed")
        self.assertEqual(CSIParser().parse("I (42) wifi: initialized").kind, "noise")


class QualityTests(unittest.TestCase):
    def frame(self, timestamp=0, **source):
        return CSIParser().parse(row(local_timestamp=str(timestamp), **source)).frame

    def test_device_wrap_and_reset(self):
        result = timing_summary([self.frame(2**32 - 10000), self.frame(0), self.frame(10000)])
        self.assertTrue(result["available"])
        self.assertEqual(result["sample_rate_hz"], 100)
        self.assertEqual(result["timestamp_wraps"], 1)
        self.assertEqual(result["interval_jitter_stddev_ms"], 0)
        self.assertFalse(timing_summary([self.frame(10000), self.frame(5000)])["available"])
        self.assertFalse(timing_summary([self.frame()])["available"])

    def test_invalid_leading_pairs_do_not_shift_indices(self):
        frames = [self.frame(), self.frame(first_word="1")]
        result = amplitude_summary(frames)
        self.assertEqual(result["invalid_leading_samples_excluded"], 4)
        self.assertEqual(result["per_pair"][0]["count"], 1)
        self.assertEqual(result["per_pair"][2]["count"], 2)
        self.assertEqual(result["per_pair"][2]["mean"], 17)

    def test_counter_gaps_do_not_claim_radio_loss(self):
        result = counter_summary([self.frame(id="0"), self.frame(id="3")])
        self.assertEqual(result["missing_between_observed"], 2)
        self.assertIsNone(result["radio_packet_loss_rate"])
        self.assertFalse(counter_summary([self.frame(id="4"), self.frame(id="0")])["available"])


class CLITests(unittest.TestCase):
    def run_cli(self, *args, input=None):
        return subprocess.run([sys.executable, "-m", "csi_lab", *map(str, args)],
                              cwd=ROOT, input=input, capture_output=True)

    def capture_args(self, output):
        return ["capture", "--output", output, "--node", "rx-01", "--label", "empty",
                "--session", "test", "--synthetic"]

    def test_fixture_capture_summary_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "capture"
            fixture = ROOT / "examples/synthetic.csv"
            args = [*self.capture_args(output), "--input", fixture]
            result = self.run_cli(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((output / "raw.log").read_bytes(), fixture.read_bytes())
            metadata = json.loads((output / "metadata.json").read_text())
            self.assertTrue(metadata["synthetic"])
            self.assertEqual(metadata["counts"], {"lines": 9, "header": 2, "noise": 1, "malformed": 2, "frame": 4})
            summary_result = self.run_cli("summarize", output)
            self.assertEqual(summary_result.returncode, 0, summary_result.stderr)
            report = json.loads(summary_result.stdout)
            self.assertEqual(report["groups"][0]["timing"]["sample_rate_hz"], 75)
            self.assertEqual(report["groups"][0]["record_counter"]["missing_between_observed"], 1)
            before = {path.name: path.read_bytes() for path in output.iterdir()}
            self.assertEqual(self.run_cli(*args).returncode, 2)
            self.assertEqual(before, {path.name: path.read_bytes() for path in output.iterdir()})

    def test_stdin_malformed_counts_no_frames_and_missing_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "invalid"
            data = b"boot\nCSI_DATA,invalid\n\xff\n"
            result = self.run_cli(*self.capture_args(output), "--input", "-", input=data)
            self.assertEqual(result.returncode, 2)
            self.assertEqual((output / "raw.log").read_bytes(), data)
            metadata = json.loads((output / "metadata.json").read_text())
            self.assertEqual(metadata["error"], "no_valid_frames")
            self.assertEqual(metadata["counts"]["malformed"], 2)
            self.assertEqual(metadata["status"], "failed")
            missing = Path(temporary) / "missing"
            self.assertEqual(self.run_cli(*self.capture_args(missing), "--input", missing / "absent").returncode, 2)
            self.assertEqual(json.loads((missing / "metadata.json").read_text())["status"], "failed")

    def test_separates_sources_channel_and_lengths(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "mixed"
            data = (row() + row(mac="02:00:00:00:00:02") + row(channel="11") + row(data="[3,4]", len="2")).encode()
            result = self.run_cli(*self.capture_args(output), "--input", "-", input=data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(summarize(output)["groups"]), 4)

    def test_final_unterminated_line_and_frame_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "final"
            data = row().rstrip().encode()
            result = self.run_cli(*self.capture_args(output), "--input", "-", input=data)
            self.assertEqual(result.returncode, 0, result.stderr)
            limited = Path(temporary) / "limited"
            result = self.run_cli(*self.capture_args(limited), "--input", "-", "--max-frames", "1", input=(row() + row()).encode())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((limited / "raw.log").read_bytes(), row().encode())


if __name__ == "__main__":
    unittest.main()
