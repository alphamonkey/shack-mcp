"""Shared data types and the stable content-hash IDs that make ingest idempotent.

A frame's identity is derived from its content plus a 30-second time bucket:
the same packet heard twice via different digipeat paths within a bucket is
one row. See docs/lessons/01-architecture.md.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime

FRAME_BUCKET_S = 30


def frame_id(source_call: str, info: str, received_at: datetime) -> str:
    """Stable ID for an APRS frame: sha256 of source|info|30s-bucket."""
    bucket = int(received_at.timestamp() / FRAME_BUCKET_S)
    return hashlib.sha256(f"{source_call}|{info}|{bucket}".encode()).hexdigest()


def spot_id(mode: str, slot_utc: datetime, dial_freq_hz: int, message: str) -> str:
    """Stable ID for an FT8/WSPR spot: sha256 of mode|slot|dial|message."""
    return hashlib.sha256(
        f"{mode}|{slot_utc.isoformat()}|{dial_freq_hz}|{message}".encode()
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class AprsFrame:
    frame_id: str
    received_at: datetime
    source_call: str
    dest: str
    path: str
    info: str
    lat: float | None
    lon: float | None
    altitude_m: float | None
    symbol: str | None
    comment: str | None
    raw_hex: str | None
    collector: str


@dataclass(frozen=True, slots=True)
class Spot:
    spot_id: str
    mode: str  # 'ft8' | 'wspr'
    slot_utc: datetime
    band: str
    dial_freq_hz: int
    audio_freq_hz: int
    snr_db: float
    dt_s: float
    message: str
    collector: str
    de_call: str | None = None
    grid: str | None = None
