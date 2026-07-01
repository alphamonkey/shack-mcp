"""Replay collector: streams recorded fixtures into the DB — the zero-hardware path.

Timestamps are end-anchored: the fixture's last frame lands "just now", so
"what was heard in the last hour?" works immediately after a replay.

The anchor is floored to a 30-second boundary. That isn't cosmetic: frame
dedupe hashes a 30 s time bucket (Lesson 01), and flooring pins every fixture
frame to a deterministic position within its bucket — so the digipeated
duplicates in the fixture always dedupe, regardless of when you run the demo.
"""

import json
import math
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable

from shack_mcp.collectors.base import Collector
from shack_mcp.decode.aprs import parse_tnc2
from shack_mcp.models import FRAME_BUCKET_S
from shack_mcp.store.db import insert_frame


def sleep_intervals(offsets: list[float], speed: float) -> list[float]:
    """Per-frame sleeps for a fixture timeline scaled by `speed`.

    speed=1 replays in real time, 60 replays a minute per second, 0 is instant.
    """
    if speed <= 0:
        return [0.0] * len(offsets)
    naps = [0.0]
    for prev, cur in zip(offsets, offsets[1:]):
        naps.append((cur - prev) / speed)
    return naps


class ReplayCollector(Collector):
    name = "replay"

    def __init__(
        self,
        conn,
        fixture: Path,
        speed: float = 60.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        super().__init__(conn)
        self.fixture = Path(fixture)
        self.speed = speed
        self.sleep_fn = sleep_fn
        self.now_fn = now_fn

    def work(self) -> int:
        entries = [
            json.loads(line)
            for line in self.fixture.read_text().splitlines()
            if line.strip()
        ]
        if not entries:
            return 0

        offsets = [e["t_offset_s"] for e in entries]
        naps = sleep_intervals(offsets, self.speed)
        last = offsets[-1]

        # End-anchor on a bucket boundary (see module docstring).
        end_ts = math.floor(self.now_fn().timestamp() / FRAME_BUCKET_S) * FRAME_BUCKET_S
        anchor_end = datetime.fromtimestamp(end_ts, UTC)

        inserted = 0
        for entry, nap in zip(entries, naps):
            if self._stop:
                break
            self.sleep_fn(nap)
            received_at = anchor_end - timedelta(seconds=last - entry["t_offset_s"])
            frame = parse_tnc2(entry["tnc2"], received_at=received_at, collector=self.name)
            if frame is not None and insert_frame(self.conn, frame):
                inserted += 1
        self.heartbeat({"phase": "replayed", "fixture": self.fixture.name, "frames": inserted})
        return inserted
