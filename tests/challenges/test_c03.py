"""Challenge 03 acceptance tests. Run: pytest -m challenge -k c03"""

import pytest

from challenges.c03_kiss_and_ax25 import decode_address, kiss_unescape

pytestmark = pytest.mark.challenge

FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD


class TestKissUnescape:
    def test_passthrough(self):
        assert kiss_unescape(b"hello world") == b"hello world"

    def test_both_escapes(self):
        assert kiss_unescape(bytes([FESC, TFEND])) == bytes([FEND])
        assert kiss_unescape(bytes([FESC, TFESC])) == bytes([FESC])

    def test_mixed_stream(self):
        raw = b"a" + bytes([FESC, TFEND]) + b"b" + bytes([FESC, TFESC]) + b"c"
        assert kiss_unescape(raw) == b"a" + bytes([FEND]) + b"b" + bytes([FESC]) + b"c"

    def test_substitutions_do_not_cascade(self):
        # FESC TFESC then a bare TFEND: decodes to FESC, TFEND — the produced
        # FESC must NOT combine with the following byte for a second round.
        assert kiss_unescape(bytes([FESC, TFESC, TFEND])) == bytes([FESC, TFEND])

    def test_lone_special_bytes_pass_through(self):
        # TFEND/TFESC are ordinary bytes unless preceded by FESC.
        assert kiss_unescape(bytes([TFEND, TFESC])) == bytes([TFEND, TFESC])


class TestDecodeAddress:
    # Real bytes off the air (Mendocino county NET/ROM node).
    def test_real_dest_id(self):
        assert decode_address(bytes([0x92, 0x88, 0x40, 0x40, 0x40, 0x40, 0x60])) == (
            "ID", 0, False,
        )

    def test_real_source_w6pkt(self):
        assert decode_address(bytes([0xAE, 0x6C, 0xA0, 0x96, 0xA8, 0x40, 0x61])) == (
            "W6PKT", 0, False,
        )

    def test_ssid_and_h_bit(self):
        # Same callsign, SSID octet 0xF5: W6PKT-10, already digipeated.
        assert decode_address(bytes([0xAE, 0x6C, 0xA0, 0x96, 0xA8, 0x40, 0xF5])) == (
            "W6PKT", 10, True,
        )

    def test_padding_stripped_but_not_more(self):
        # "K6X" padded with three spaces; K6X comes back clean.
        addr = bytes([0x96, 0x6C, 0xB0, 0x40, 0x40, 0x40, 0x62])
        assert decode_address(addr) == ("K6X", 1, False)
