"""KISS framing: what direwolf's TCP port 8001 actually speaks.

A KISS stream is FEND-delimited frames; inside each frame the first byte is
port/command (0x00 = data on port 0) and the payload is a raw AX.25 frame
with FEND/FESC bytes escaped. The deframer must survive arbitrary chunk
boundaries — TCP does not respect frame edges.
"""

import pytest

from shack_mcp.decode.kiss import FEND, FESC, TFEND, TFESC, KissDeframer, kiss_unescape


class TestUnescape:
    def test_plain_passthrough(self):
        assert kiss_unescape(b"hello") == b"hello"

    def test_escaped_fend(self):
        assert kiss_unescape(bytes([FESC, TFEND])) == bytes([FEND])

    def test_escaped_fesc(self):
        assert kiss_unescape(bytes([FESC, TFESC])) == bytes([FESC])

    def test_mixed(self):
        raw = b"a" + bytes([FESC, TFEND]) + b"b" + bytes([FESC, TFESC]) + b"c"
        assert kiss_unescape(raw) == b"a" + bytes([FEND]) + b"b" + bytes([FESC]) + b"c"


def _kiss_wrap(payload: bytes, cmd: int = 0x00) -> bytes:
    """Test helper: wrap an (already-escaped) payload as one KISS data frame."""
    return bytes([FEND, cmd]) + payload + bytes([FEND])


class TestDeframer:
    def test_single_frame(self):
        d = KissDeframer()
        assert d.feed(_kiss_wrap(b"AX25DATA")) == [b"AX25DATA"]

    def test_two_frames_one_chunk(self):
        d = KissDeframer()
        assert d.feed(_kiss_wrap(b"one") + _kiss_wrap(b"two")) == [b"one", b"two"]

    def test_frame_split_across_chunks(self):
        d = KissDeframer()
        blob = _kiss_wrap(b"split-me")
        assert d.feed(blob[:5]) == []
        assert d.feed(blob[5:]) == [b"split-me"]

    def test_split_at_every_boundary(self):
        blob = _kiss_wrap(b"x" + bytes([FESC, TFEND]) + b"y")
        for cut in range(1, len(blob)):
            d = KissDeframer()
            frames = d.feed(blob[:cut]) + d.feed(blob[cut:])
            assert frames == [b"x" + bytes([FEND]) + b"y"], f"cut={cut}"

    def test_back_to_back_fends_ignored(self):
        d = KissDeframer()
        assert d.feed(bytes([FEND, FEND, FEND]) + _kiss_wrap(b"ok")) == [b"ok"]

    def test_escapes_unwrapped(self):
        payload = bytes([FESC, TFEND, FESC, TFESC])
        d = KissDeframer()
        assert d.feed(_kiss_wrap(payload)) == [bytes([FEND, FESC])]

    def test_non_data_command_dropped(self):
        # cmd 0x06 = SetHardware; a TNC may emit these, we only want data.
        d = KissDeframer()
        frames = d.feed(_kiss_wrap(b"nope", cmd=0x06) + _kiss_wrap(b"yes", cmd=0x00))
        assert frames == [b"yes"]

    def test_port_nibble_still_data(self):
        # 0x10 = data frame on TNC port 1 (dual-port TNCs); still payload.
        d = KissDeframer()
        assert d.feed(_kiss_wrap(b"portone", cmd=0x10)) == [b"portone"]

    def test_empty_frame_dropped(self):
        d = KissDeframer()
        assert d.feed(bytes([FEND, 0x00, FEND])) == []
