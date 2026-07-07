"""Slot-aligned WAV slicing from a continuous audio stream.

FT8 lives in 15-second slots aligned to UTC :00/:15/:30/:45; WSPR in
120-second slots on even minutes. The cardinal rule: ONE continuous SDR
stream, sliced in software — never respawn rtl_fm per slot (USB re-open
costs a second you don't have, and you'd hole-punch every boundary).

Alignment strategy: anchor once against the wall clock, discard samples
until the next boundary, then count frames — the stream itself is the
clock thereafter (24000 frames = one second, says the dongle). A dongle
crystal's ppm error drifts this by milliseconds over a rotation dwell,
which FT8's +/-2s DT tolerance absorbs; the wall clock being *right*
(chrony!) matters far more — see Lesson 06.
"""

import math
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator

from shack_mcp.radio.capture import AudioCapture

FT8_SLOT_S = 15
WSPR_SLOT_S = 120


def slot_start(t: datetime, slot_s: int) -> datetime:
    """Start of the slot containing t."""
    return datetime.fromtimestamp(
        math.floor(t.timestamp() / slot_s) * slot_s, UTC
    )


def next_slot_start(t: datetime, slot_s: int) -> datetime:
    """First slot boundary at or after t (t exactly on a boundary counts).

    Challenge c06 rebuilds this — the edge cases are the whole point.
    """
    start = slot_start(t, slot_s)
    return start if start == t else start + timedelta(seconds=slot_s)


def _read_exact(stream, n: int) -> bytes:
    """Read exactly n bytes unless the stream ends first."""
    chunks = []
    remaining = n
    while remaining > 0:
        data = stream.read(remaining)
        if not data:
            break
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


class WavSlicer:
    """Consume an AudioCapture stream; yield (slot_utc, wav_path) per slot.

    Partial slots are never emitted: a stream that dies mid-slot ends the
    iterator, because a truncated slot decodes as silence and lies about
    band conditions.
    """

    def __init__(
        self,
        audio: AudioCapture,
        out_dir: str | Path,
        slot_s: int,
        label: str = "slot",
        now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.audio = audio
        self.out_dir = Path(out_dir)
        self.slot_s = slot_s
        self.label = label
        self.now_fn = now_fn

    def slots(self) -> Iterator[tuple[datetime, Path]]:
        rate = self.audio.sample_rate
        slot_bytes = self.slot_s * rate * 2
        self.out_dir.mkdir(parents=True, exist_ok=True)

        stream = self.audio.start()
        try:
            now = self.now_fn()
            slot = next_slot_start(now, self.slot_s)
            skip = int((slot - now).total_seconds() * rate) * 2
            if len(_read_exact(stream, skip)) < skip:
                return  # died before the first boundary
            while True:
                data = _read_exact(stream, slot_bytes)
                if len(data) < slot_bytes:
                    return
                path = self.out_dir / f"{self.label}_{slot:%Y%m%dT%H%M%S}.wav"
                with wave.open(str(path), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(data)
                yield slot, path
                slot += timedelta(seconds=self.slot_s)
        finally:
            self.audio.stop()
