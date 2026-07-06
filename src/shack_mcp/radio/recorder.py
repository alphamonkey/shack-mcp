"""WAV recording off an AudioCapture stream.

Duration is accounted in *frames written*, not wall clock — the stream is
the truth. EOF before the target duration (dongle unplugged, rtl_fm died)
ends the recording with what was captured; the caller decides whether a
short file is failure or treasure.
"""

import wave
from pathlib import Path
from typing import Callable

from shack_mcp.radio.capture import AudioCapture


def record_wav(
    audio: AudioCapture,
    path: Path,
    duration_s: float,
    heartbeat_fn: Callable[[float], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> float:
    """Record 16-bit mono for duration_s; returns seconds actually written."""
    rate = audio.sample_rate
    total_frames = int(duration_s * rate)
    chunk_frames = rate  # ~1 s per read: heartbeat/stop granularity
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    stream = audio.start()
    written = 0
    try:
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            while written < total_frames:
                if should_stop is not None and should_stop():
                    break
                data = stream.read(min(chunk_frames, total_frames - written) * 2)
                if not data:
                    break  # stream ended early; keep what we have
                w.writeframes(data)
                written += len(data) // 2
                if heartbeat_fn is not None:
                    heartbeat_fn(written / rate)
    finally:
        audio.stop()
    return written / rate
