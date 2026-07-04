"""`shack fixtures import`: turn raw packet dumps into replayable fixtures.

Two dump dialects: `kiss` (FEND-delimited, what you get logging a TNC's
serial/TCP stream) and `ax25fcs` (bare AX.25 frames each trailed by their
FCS, back to back — the format of the operator's old Mendocino captures).
"""

import json

from shack_mcp.decode.ax25 import crc16_x25, encode_ui_frame
from shack_mcp.decode.kiss import FEND
from shack_mcp.fixtures import dump_to_fixture

APRS_1 = encode_ui_frame("K6TST-9", "APRS", ["WIDE1-1*"], b"!3745.60N/12226.90W>one")
APRS_2 = encode_ui_frame("N6DEMO", "APRS", [], b">two")
NETROM = encode_ui_frame("W6PKT", "NODES", [], b"\xffSKUNK ", pid=0xCF)


def _fcs_blob(frames):
    out = b""
    for f in frames:
        fcs = crc16_x25(f)
        out += f + bytes([fcs & 0xFF, fcs >> 8])
    return out


def _kiss_blob(frames):
    out = b""
    for f in frames:
        out += bytes([FEND, 0x00]) + f + bytes([FEND])
    return out


class TestAx25Fcs:
    def test_converts_and_counts(self):
        entries, stats = dump_to_fixture(_fcs_blob([APRS_1, NETROM, APRS_2]), "ax25fcs")
        assert stats.frames == 3
        assert stats.converted == 2  # NET/ROM is AX.25 but not UI/F0
        assert stats.aprs == 2
        assert [e["tnc2"] for e in entries] == [
            "K6TST-9>APRS,WIDE1-1*:!3745.60N/12226.90W>one",
            "N6DEMO>APRS:>two",
        ]

    def test_spacing_builds_the_timeline(self):
        entries, _ = dump_to_fixture(_fcs_blob([APRS_1, APRS_2]), "ax25fcs", spacing=7.5)
        assert [e["t_offset_s"] for e in entries] == [0.0, 7.5]

    def test_plain_text_beacons_count_as_aprs(self):
        # aprslib accepts bare-text beacons (format "beacon"), so an old
        # NET/ROM node's ID broadcast replays as a position-less frame.
        beacon = encode_ui_frame("W6PKT", "ID", [], b"Network Node (SKUNK)\r")
        entries, stats = dump_to_fixture(_fcs_blob([beacon]), "ax25fcs")
        assert stats.converted == 1
        assert stats.aprs == 1
        assert entries[0]["tnc2"].startswith("W6PKT>ID:")


class TestKiss:
    def test_kiss_dump(self):
        entries, stats = dump_to_fixture(_kiss_blob([APRS_1, APRS_2]), "kiss")
        assert stats.frames == 2
        assert len(entries) == 2


def test_entries_are_valid_fixture_jsonl(tmp_path):
    # The importer's output must round-trip through the replay collector's
    # expectations: json lines with t_offset_s + tnc2.
    entries, _ = dump_to_fixture(_fcs_blob([APRS_1]), "ax25fcs")
    line = json.dumps(entries[0])
    back = json.loads(line)
    assert set(back) == {"t_offset_s", "tnc2"}
