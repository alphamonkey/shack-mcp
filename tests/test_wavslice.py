"""Slot math + WAV slicing: UTC boundaries, frame-counted time, no partials."""

import io
import wave
from datetime import UTC, datetime, timedelta

import pytest

from shack_mcp.radio.wavslice import (
    FT8_SLOT_S,
    WSPR_SLOT_S,
    WavSlicer,
    next_slot_start,
    slot_start,
)

T = datetime(2026, 7, 7, 12, 0, 7, tzinfo=UTC)  # mid-slot


class TestSlotMath:
    def test_mid_slot_rounds_up(self):
        assert next_slot_start(T, FT8_SLOT_S) == T.replace(second=15)

    def test_exact_boundary_is_its_own_slot(self):
        b = T.replace(second=30)
        assert next_slot_start(b, FT8_SLOT_S) == b

    def test_microsecond_past_boundary_waits_for_next(self):
        b = T.replace(second=30, microsecond=1)
        assert next_slot_start(b, FT8_SLOT_S) == T.replace(second=45)

    def test_wspr_two_minute_slots(self):
        t = datetime(2026, 7, 7, 12, 1, 30, tzinfo=UTC)
        assert next_slot_start(t, WSPR_SLOT_S) == datetime(2026, 7, 7, 12, 2, tzinfo=UTC)

    def test_slot_start_floors(self):
        assert slot_start(T, FT8_SLOT_S) == T.replace(second=0)


class FakeAudio:
    sample_rate = 12000

    def __init__(self, seconds: float):
        self._stream = io.BytesIO(b"\x01\x00" * int(seconds * self.sample_rate))

    def start(self):
        return self._stream

    def stop(self):
        pass


class TestWavSlicer:
    def test_aligns_then_slices_and_drops_partial(self, tmp_path):
        # Anchor at :07 -> discard 8 s, two full 15 s slots, 2 s remainder dropped.
        slicer = WavSlicer(FakeAudio(40.0), tmp_path, FT8_SLOT_S,
                           label="20m_ft8", now_fn=lambda: T)
        out = list(slicer.slots())
        assert [s for s, _ in out] == [T.replace(second=15), T.replace(second=30)]
        assert out[0][1].name == "20m_ft8_20260707T120015.wav"
        with wave.open(str(out[0][1])) as w:
            assert w.getnframes() == 15 * 12000
            assert w.getframerate() == 12000

    def test_stream_dying_before_first_boundary_yields_nothing(self, tmp_path):
        slicer = WavSlicer(FakeAudio(3.0), tmp_path, FT8_SLOT_S, now_fn=lambda: T)
        assert list(slicer.slots()) == []

    def test_boundary_anchor_skips_nothing(self, tmp_path):
        b = T.replace(second=15)
        slicer = WavSlicer(FakeAudio(15.0), tmp_path, FT8_SLOT_S, now_fn=lambda: b)
        (slot, _), = slicer.slots()
        assert slot == b
