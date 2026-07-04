"""AX.25: addresses are bit-shifted, frames are UI+PID-gated, FCS is CRC-16/X-25.

The "real vectors" below are bytes from an actual Mendocino-county NET/ROM
capture (dest ID, source W6PKT) — decode by hand once and you never forget
why every callsign byte is doubled.
"""

import pytest

from shack_mcp.decode.aprs import parse_tnc2
from shack_mcp.decode.ax25 import (
    ax25_to_tnc2,
    crc16_x25,
    decode_address,
    encode_address,
    encode_ui_frame,
    split_fcs_stream,
)

# Real bytes off the air: "ID" (dest, not last) and "W6PKT"-0 (source, last).
DEST_ID = bytes([0x92, 0x88, 0x40, 0x40, 0x40, 0x40, 0x60])
SRC_W6PKT = bytes([0xAE, 0x6C, 0xA0, 0x96, 0xA8, 0x40, 0x61])


class TestAddresses:
    def test_decode_real_dest(self):
        assert decode_address(DEST_ID) == ("ID", 0, False)

    def test_decode_real_source(self):
        assert decode_address(SRC_W6PKT) == ("W6PKT", 0, False)

    def test_decode_ssid_and_hbit(self):
        # W6PKT-10, H bit (has-been-repeated) set: ssid byte 0xF5
        addr = SRC_W6PKT[:6] + bytes([0xF5])
        assert decode_address(addr) == ("W6PKT", 10, True)

    def test_encode_decode_roundtrip(self):
        addr = encode_address("KJ6HB", ssid=11, hbit=True)
        assert decode_address(addr) == ("KJ6HB", 11, True)

    def test_encode_matches_real_bytes(self):
        assert encode_address("ID")[:6] == DEST_ID[:6]
        assert encode_address("W6PKT", last=True) == SRC_W6PKT


class TestCrc:
    def test_known_check_value(self):
        # CRC-16/X-25 standard check: crc(b"123456789") == 0x906E
        assert crc16_x25(b"123456789") == 0x906E

    def test_empty(self):
        assert crc16_x25(b"") == 0x0000


class TestUiFrames:
    def test_roundtrip_through_aprslib(self):
        info = b"!3745.00N/12225.00W>rolling"
        frame = encode_ui_frame("K6XYZ-9", "APRS", ["WIDE1-1*"], info)
        tnc2 = ax25_to_tnc2(frame)
        assert tnc2 == "K6XYZ-9>APRS,WIDE1-1*:!3745.00N/12225.00W>rolling"
        from datetime import UTC, datetime

        parsed = parse_tnc2(tnc2, received_at=datetime.now(UTC), collector="test")
        assert parsed is not None
        assert parsed.source_call == "K6XYZ-9"
        assert parsed.lat == pytest.approx(37.75, abs=0.01)

    def test_no_path(self):
        frame = encode_ui_frame("N6QQQ-7", "APRS", [], b">on the trail")
        assert ax25_to_tnc2(frame) == "N6QQQ-7>APRS:>on the trail"

    def test_star_marks_last_repeated_digi_only(self):
        frame = encode_ui_frame(
            "K6XYZ-9", "APRS", ["W6PW-3*", "WIDE2-1"], b">hi"
        )
        assert ax25_to_tnc2(frame) == "K6XYZ-9>APRS,W6PW-3*,WIDE2-1:>hi"

    def test_netrom_pid_rejected(self):
        # NET/ROM (PID 0xCF) is AX.25 but not APRS — like the SKUNK NODES frames.
        frame = encode_ui_frame("W6PKT", "NODES", [], b"\xffSKUNK ", pid=0xCF)
        assert ax25_to_tnc2(frame) is None

    def test_non_ui_control_rejected(self):
        frame = bytearray(encode_ui_frame("W6PKT", "ID", [], b"x"))
        frame[14] = 0x2F  # SABM, not UI
        assert ax25_to_tnc2(bytes(frame)) is None

    def test_runt_frame_rejected(self):
        assert ax25_to_tnc2(b"\x00" * 10) is None


class TestFcsStream:
    """His packet dump format: AX.25 frames back-to-back, each + 2-byte FCS."""

    def _blob(self, frames: list[bytes]) -> bytes:
        out = b""
        for f in frames:
            fcs = crc16_x25(f)
            out += f + bytes([fcs & 0xFF, fcs >> 8])  # FCS is little-endian
        return out

    def test_splits_two_frames(self):
        f1 = encode_ui_frame("W6PKT", "ID", [], b"Network Node (SKUNK)\r")
        f2 = encode_ui_frame("W6PKT", "NODES", [], b"\xffSKUNK ", pid=0xCF)
        assert split_fcs_stream(self._blob([f1, f2])) == [f1, f2]

    def test_resyncs_past_garbage(self):
        f1 = encode_ui_frame("W6PKT", "ID", [], b"beacon one")
        f2 = encode_ui_frame("W6PKT-10", "BEACON", [], b"beacon two")
        blob = b"\x13\x37\xff" + self._blob([f1]) + b"\x00\x00" + self._blob([f2])
        assert split_fcs_stream(blob) == [f1, f2]

    def test_empty_and_pure_garbage(self):
        assert split_fcs_stream(b"") == []
        assert split_fcs_stream(b"\x01\x02\x03\x04" * 10) == []
