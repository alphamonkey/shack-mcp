"""jt9/wsprd output parsing + argv — testable with wsjtx not installed."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from shack_mcp.decode.jt9 import Jt9Decoder, extract_call_grid, parse_jt9
from shack_mcp.decode.wsprd import WsprdDecoder, parse_wsprd

SLOT = datetime(2026, 7, 7, 12, 0, 15, tzinfo=UTC)
DIAL_20M = 14_074_000

JT9_OUT = """\
000015  -9  0.2 1204 ~  CQ W1ABC FN42
000015   3 -0.1 2450 ~  W1ABC K6XYZ R-07
000015 -18  0.9  512 ~  CQ DX EA1AA IN73
jt9 exit codes or noise lines are ignored
"""


class TestJt9Parse:
    def test_parses_decodes(self):
        spots = parse_jt9(JT9_OUT, DIAL_20M, SLOT)
        assert len(spots) == 3
        s = spots[0]
        assert (s.mode, s.band, s.snr_db, s.audio_freq_hz) == ("ft8", "20m", -9.0, 1204)
        assert s.message == "CQ W1ABC FN42"
        assert s.de_call == "W1ABC" and s.grid == "FN42"
        assert len(s.spot_id) == 64

    def test_sender_is_last_call_token(self):
        s = parse_jt9(JT9_OUT, DIAL_20M, SLOT)[1]
        assert s.de_call == "K6XYZ"  # directed reply: sender is second call
        assert s.grid is None  # R-07 is a report, not a grid

    def test_cq_dx_modifier_skipped(self):
        s = parse_jt9(JT9_OUT, DIAL_20M, SLOT)[2]
        assert s.de_call == "EA1AA" and s.grid == "IN73"

    def test_spot_ids_are_stable(self):
        a = parse_jt9(JT9_OUT, DIAL_20M, SLOT)
        b = parse_jt9(JT9_OUT, DIAL_20M, SLOT)
        assert [x.spot_id for x in a] == [y.spot_id for y in b]


class TestExtractCallGrid:
    def test_hashed_calls_and_free_text_give_none(self):
        assert extract_call_grid("TNX 73 GL") == (None, None)

    def test_rr73_not_mistaken_for_grid_or_call(self):
        call, grid = extract_call_grid("W1ABC K6XYZ RR73")
        assert call == "K6XYZ" and grid is None


class TestWsprdParse:
    OUT = "0002 -21  0.4  14.097045  0  K1ABC FN42 37\nnot a decode\n"

    def test_parses_and_derives_audio_offset(self):
        (s,) = parse_wsprd(self.OUT, 14_095_600, SLOT)
        assert (s.mode, s.band, s.de_call, s.grid) == ("wspr", "20m", "K1ABC", "FN42")
        assert s.audio_freq_hz == 1445
        assert s.message == "K1ABC FN42 37"


class TestAdapters:
    def test_jt9_argv(self):
        assert Jt9Decoder().argv(Path("/x/slot.wav")) == [
            "jt9", "--ft8", "-d", "2", "/x/slot.wav",
        ]

    def test_wsprd_argv_mhz(self):
        argv = WsprdDecoder().argv(Path("/x/s.wav"), 14_095_600)
        assert argv[argv.index("-f") + 1] == "14.095600"

    def test_decode_runs_and_parses(self):
        calls = []

        def fake_run(argv, **kw):
            calls.append(argv)
            return SimpleNamespace(stdout=JT9_OUT)

        spots = Jt9Decoder(run_fn=fake_run).decode(Path("/x.wav"), DIAL_20M, SLOT)
        assert len(spots) == 3 and calls[0][0] == "jt9"
