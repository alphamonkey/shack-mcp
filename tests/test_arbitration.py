"""The M5 flagship: live arbitration between two collectors, no hardware.

An APRS collector listens (fake TNC, fake decoder) in a background thread.
The scheduler, in the main thread, has a capture due: it leaves a preempt
note, the listener tears down its chain and yields, the capture records,
the lease frees, and the listener reclaims. This is the replay-safe
version of "the ISS is rising; APRS gets out of the way."
"""

import io
import threading
import time
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shack_mcp.collectors.aprs import AprsCollector
from shack_mcp.collectors.scheduler import SchedulerCollector
from shack_mcp.commands.captures import create_capture, list_captures
from shack_mcp.store.db import connect, init_db


class FakeAudio:
    sample_rate = 24000

    def __init__(self, seconds=1.0):
        self._stream = io.BytesIO(b"\x00\x01" * int(seconds * self.sample_rate))

    def start(self):
        return self._stream

    def stop(self):
        pass


def test_scheduler_preempts_aprs_records_and_yields_back(tmp_path):
    db = tmp_path / "arb.db"
    init_db_conn = connect(db)
    init_db(init_db_conn)
    init_db_conn.close()

    decoder_events: list[str] = []
    holder: dict = {}

    class FakeDecoder:
        def start(self):
            decoder_events.append("start")

        def stop(self):
            decoder_events.append("stop")

    class TickSource:
        def frames(self):
            while True:
                time.sleep(0.01)
                yield None

    def run_aprs():
        conn = connect(db)  # sqlite conns are per-thread
        collector = AprsCollector(
            conn, TickSource(), decoder=FakeDecoder(),
            heartbeat_s=0, wait_poll_s=0.05,
        )
        holder["collector"] = collector
        collector.work()
        conn.close()

    aprs_thread = threading.Thread(target=run_aprs, daemon=True)
    aprs_thread.start()

    conn = connect(db)
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:  # wait for the listener to settle in
            row = conn.execute("SELECT owner FROM leases").fetchone()
            if row and row[0] == "aprs":
                break
            time.sleep(0.02)
        else:
            pytest.fail("aprs collector never acquired the device")

        create_capture(
            conn, freq_hz=145_825_000,
            start=datetime.now(UTC) + timedelta(seconds=0.3),
            duration_s=1, priority=90, pass_id="25544:test",
        )
        sched = SchedulerCollector(
            conn, audio_factory=lambda f: FakeAudio(1.0), wav_dir=tmp_path / "wav"
        )

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            sched.tick()
            if list_captures(conn, status="done"):
                break
            time.sleep(0.05)
        else:
            pytest.fail("capture never completed")

        done = list_captures(conn, status="done")[0]
        with wave.open(done["wav_path"]) as w:
            assert w.getnframes() == 24000  # the full fake second

        # ...and the listener must get its radio back.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = conn.execute("SELECT owner FROM leases").fetchone()
            if row and row[0] == "aprs":
                break
            time.sleep(0.02)
        else:
            pytest.fail("aprs collector never reclaimed the device")

        assert decoder_events[:3] == ["start", "stop", "start"]  # yield + resume
    finally:
        holder["collector"].stop()
        aprs_thread.join(timeout=5)
        conn.close()
    assert not aprs_thread.is_alive()
