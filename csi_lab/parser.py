"""Parse ESP-CSI CSV, retaining source fields and exported integer samples.

Firmware may apply gain compensation before exporting signed int16 samples;
these values are not necessarily the original signed int8 CSI buffer values.
"""

import csv
import json
import math
from dataclasses import dataclass


# Older ESP-CSI examples use rx_state where recent examples use rx_format.
LEGACY_HEADER = (
    "type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,"
    "aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,"
    "secondary_channel,local_timestamp,ant,sig_len,rx_state,len,first_word,data"
).split(",")


@dataclass
class ParseResult:
    kind: str
    frame: dict | None = None
    error: str | None = None


class CSIParser:
    def __init__(self):
        self.header: list[str] | None = None

    def parse(self, line: str) -> ParseResult:
        """Return header/noise/frame/malformed; boot messages are ordinary noise."""
        try:
            row = next(csv.reader([line], strict=True))
        except csv.Error:
            return ParseResult("malformed" if line.startswith("CSI_DATA") else "noise",
                               error="invalid_csv")
        if not row:
            return ParseResult("noise")
        row = [value.strip() for value in row]
        if row[0].lower() == "type" and "data" in row:
            if len(set(row)) != len(row) or not {"mac", "channel", "len", "data"}.issubset(row):
                # Do not keep using an earlier schema after a broken new header.
                self.header = None
                return ParseResult("malformed", error="invalid_header")
            self.header = row
            return ParseResult("header")
        if row[0] != "CSI_DATA":
            return ParseResult("noise")
        header = self.header or LEGACY_HEADER
        if len(row) != len(header):
            return ParseResult("malformed", error="column_count")
        source = dict(zip(header, row))
        try:
            values = json.loads(source["data"])
            if not isinstance(values, list) or not values:
                raise ValueError("empty_or_nonlist_csi")
            if any(type(value) is not int or not -32768 <= value <= 32767 for value in values):
                raise ValueError("invalid_csi_sample")
            if len(values) % 2:
                raise ValueError("odd_csi_length")
            if int(source["len"]) != len(values):
                raise ValueError("csi_length_mismatch")
            first_word = source.get("first_word_invalid", source.get("first_word"))
            if first_word not in ("0", "1"):
                raise ValueError("invalid_first_word_flag")
            if first_word == "1" and len(values) < 4:
                raise ValueError("invalid_first_word_length")
            timestamp = source.get("local_timestamp")
            timestamp_us = int(timestamp) if timestamp not in (None, "") else None
            if timestamp_us is not None and not 0 <= timestamp_us < 2**32:
                raise ValueError("invalid_device_timestamp")
        except (ValueError, TypeError, KeyError) as exc:
            reason = str(exc)
            known = {"empty_or_nonlist_csi", "invalid_csi_sample", "odd_csi_length",
                     "csi_length_mismatch", "invalid_first_word_flag", "invalid_first_word_length",
                     "invalid_device_timestamp"}
            return ParseResult("malformed", error=reason if reason in known else "invalid_fields")
        valid = values[4:] if first_word == "1" else values
        amplitude = [math.hypot(valid[i], valid[i + 1]) for i in range(0, len(valid), 2)]
        return ParseResult("frame", {
            "source": source,
            "csi": values,
            "csi_order": "imaginary,real",
            "first_word_invalid": first_word == "1",
            "amplitude": amplitude,
            "device_timestamp_us": timestamp_us,
            "format_basis": "header" if self.header else "legacy_25_columns",
        })
