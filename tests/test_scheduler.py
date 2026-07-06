"""Scheduler collector under a fake clock: commands, captures, leases.

sleep_fn advances the same clock now_fn reads — the whole scheduler runs
in simulated time, so a 10-minute capture negotiation tests in
milliseconds. (The threaded real-time version lives in test_arbitration.)
"""

import io
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shack_mcp.collectors.scheduler import SchedulerCollector
from shack_mcp.commands.captures import create_capture, list_captures
from shack_mcp.commands.queue import enqueue
from shack_mcp.devices.leases import acquire, ensure_device, preempt_requested, release
from shack_mcp.radio.recorder import record_wav
from shack_mcp.store.db import connect, init_db

TLE_FIXTURE = Path(__file__).parent.parent / "fixtures" / "tle" / "amateur.tle"
T0 = datetime(2026, 7, 6, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)


class FakeAudio:
    sample_rate = 24000

    def __init__(self, seconds: float):
        self._stream = io.BytesIO(b"\x00\x01" * int(seconds * self.sample_rate))

    def start(self):
        return self._stream

    def stop(self):
        pass


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "sched.db")
    init_db(c)
    ensure_device(c, "rtlsdr-0", driver="rtlsdr")
    yield c
    c.close()


def _scheduler(conn, clock, tmp_path, audio_seconds=10.0):
    return SchedulerCollector(
        conn,
        audio_factory=lambda freq: FakeAudio(audio_seconds),
        wav_dir=tmp_path / "wav",
        sleep_fn=clock.sleep,
        now_fn=clock.now,
        fetch_tles_fn=lambda group: TLE_FIXTURE.read_text(),
    )


class TestRecorder:
    def test_records_exact_duration(self, tmp_path):
        path = tmp_path / "x.wav"
        got = record_wav(FakeAudio(5.0), path, duration_s=2.0)
        assert got == 2.0
        with wave.open(str(path)) as w:
            assert w.getnframes() == 48000
            assert w.getframerate() == 24000

    def test_early_eof_keeps_partial(self, tmp_path):
        got = record_wav(FakeAudio(1.0), tmp_path / "y.wav", duration_s=10.0)
        assert got == 1.0  # dongle died; one second of treasure remains

    def test_should_stop_cuts_recording(self, tmp_path):
        got = record_wav(
            FakeAudio(10.0), tmp_path / "z.wav", duration_s=10.0,
            should_stop=lambda: True,
        )
        assert got == 0.0


class TestCommands:
    def test_refresh_tles_command_executes(self, conn, tmp_path):
        clock = Clock()
        cid = enqueue(conn, "scheduler", "refresh_tles", now_fn=clock.now)
        _scheduler(conn, clock, tmp_path).tick()
        status, result = conn.execute(
            "SELECT status, result_json FROM commands WHERE command_id=?", (cid,)
        ).fetchone()
        assert status == "done" and '"new": 93' in result
        assert conn.execute("SELECT COUNT(*) FROM tles").fetchone()[0] == 93

    def test_unknown_verb_fails_cleanly(self, conn, tmp_path):
        clock = Clock()
        cid = enqueue(conn, "scheduler", "explode", now_fn=clock.now)
        _scheduler(conn, clock, tmp_path).tick()
        assert conn.execute(
            "SELECT status FROM commands WHERE command_id=?", (cid,)
        ).fetchone()[0] == "failed"


class TestCaptures:
    def test_happy_path(self, conn, tmp_path):
        clock = Clock()
        cap = create_capture(conn, freq_hz=145_825_000, start=T0 + timedelta(seconds=60),
                             duration_s=2, priority=90, now_fn=clock.now)
        sched = _scheduler(conn, clock, tmp_path)

        sched.tick()  # T0: not due yet (lead 30 s)
        assert list_captures(conn, status="scheduled")

        clock.t = T0 + timedelta(seconds=40)
        sched.tick()  # due: acquire, arm, wait for start (clock advances), record
        done = list_captures(conn, status="done")
        assert len(done) == 1
        with wave.open(done[0]["wav_path"]) as w:
            assert w.getnframes() == 2 * 24000
        assert conn.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0

    def test_missed_window_fails_honestly(self, conn, tmp_path):
        clock = Clock()
        create_capture(conn, freq_hz=145_825_000, start=T0 - timedelta(seconds=120),
                       duration_s=30, priority=90, now_fn=clock.now)
        _scheduler(conn, clock, tmp_path).tick()
        failed = list_captures(conn, status="failed")
        assert failed and "missed" in failed[0]["error"]

    def test_waits_for_held_lease_then_records(self, conn, tmp_path):
        clock = Clock()
        acquire(conn, "rtlsdr-0", owner="aprs", priority=50, now_fn=clock.now)
        create_capture(conn, freq_hz=145_825_000, start=T0 + timedelta(seconds=20),
                       duration_s=2, priority=90, now_fn=clock.now)
        sched = _scheduler(conn, clock, tmp_path)

        sched.tick()  # due, but aprs holds: leave the note, don't record
        assert preempt_requested(conn, "rtlsdr-0", owner="aprs") == ("scheduler", 90)
        assert list_captures(conn, status="scheduled")

        release(conn, "rtlsdr-0", owner="aprs")  # the holder yields
        clock.t = T0 + timedelta(seconds=10)
        sched.tick()
        assert list_captures(conn, status="done")
