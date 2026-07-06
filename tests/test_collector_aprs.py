"""Live APRS collector, tested with no radio: frames come from a fake
FrameSource; the KISS TCP source is exercised against a loopback server.
"""

import socket
import threading
import time
from datetime import UTC, datetime

import pytest

from shack_mcp.collectors.aprs import AprsCollector, KissTcpFrameSource
from shack_mcp.decode.ax25 import encode_ui_frame
from shack_mcp.decode.kiss import FEND
from shack_mcp.devices.leases import acquire, release
from shack_mcp.store.db import connect, init_db

POS_INFO = b"!3745.60N/12226.90W>heading home"


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "aprs.db")
    init_db(c)
    yield c
    c.close()


class ListFrameSource:
    """Test double: replays canned AX.25 frames, with idle ticks interleaved."""

    def __init__(self, frames, idle_ticks=0):
        self._frames = frames
        self._idle = idle_ticks

    def frames(self):
        for _ in range(self._idle):
            yield None
        yield from self._frames


class TestAprsCollector:
    def test_inserts_parsed_frames_with_raw_hex(self, conn):
        ax25 = encode_ui_frame("K6XYZ-9", "APRS", ["WIDE1-1*"], POS_INFO)
        n = AprsCollector(conn, ListFrameSource([ax25])).work()
        assert n == 1
        row = conn.execute(
            "SELECT source_call, lat, raw_hex, collector FROM aprs_frames"
        ).fetchone()
        assert row[0] == "K6XYZ-9"
        assert row[1] == pytest.approx(37.76, abs=0.01)
        assert row[2] == ax25.hex()  # live frames keep their off-air bytes
        assert row[3] == "aprs"

    def test_digipeat_duplicates_dedupe(self, conn):
        direct = encode_ui_frame("K6XYZ-9", "APRS", [], POS_INFO)
        digipeated = encode_ui_frame("K6XYZ-9", "APRS", ["W6PW-3*"], POS_INFO)
        n = AprsCollector(conn, ListFrameSource([direct, digipeated])).work()
        assert n == 1  # same source|info|bucket -> one row

    def test_non_aprs_frames_skipped(self, conn):
        netrom = encode_ui_frame("W6PKT", "NODES", [], b"\xffSKUNK ", pid=0xCF)
        aprs = encode_ui_frame("N6QQQ-7", "APRS", [], b">on the trail")
        n = AprsCollector(conn, ListFrameSource([netrom, aprs])).work()
        assert n == 1

    def test_waits_politely_when_outranked(self, conn):
        # M5: a held lease means "wait", not "crash" — the scheduler will
        # give the dongle back after its capture.
        acquire(conn, "rtlsdr-0", owner="scheduler", priority=90)
        collector = AprsCollector(conn, ListFrameSource([b"x"]), heartbeat_s=0)
        collector.sleep_fn = lambda _s: collector.stop()  # one wait cycle, then out
        assert collector.work() == 0
        state = conn.execute(
            "SELECT state_json FROM collector_heartbeats WHERE collector='aprs'"
        ).fetchone()[0]
        assert "waiting" in state

    def test_yields_on_preempt_and_resumes(self, conn):
        events: list[str] = []

        class FakeDecoder:
            def start(self):
                events.append("start")

            def stop(self):
                events.append("stop")

        outer = conn

        class NoteDroppingSource:
            """Idle ticks; a 'scheduler' preempt note lands on the 3rd."""

            def __init__(self):
                self.calls = 0
                self.ticks = 0

            def frames(self):
                self.calls += 1
                if self.calls > 1:
                    return  # second session: end naturally (test exit)
                while True:
                    self.ticks += 1
                    if self.ticks == 3:
                        acquire(outer, "rtlsdr-0", owner="scheduler", priority=90)
                    yield None

        source = NoteDroppingSource()
        collector = AprsCollector(
            conn, source, decoder=FakeDecoder(), heartbeat_s=0, wait_poll_s=0.0,
        )
        # After the yield, release() hands the lease to 'scheduler', so the
        # collector waits; this sleep_fn plays the scheduler finishing up.
        collector.sleep_fn = lambda _s: release(conn, "rtlsdr-0", owner="scheduler")
        collector.work()
        # yielded (stop), then reclaimed and restarted (start), then source
        # ended and the chain wound down (stop).
        assert events == ["start", "stop", "start", "stop"]
        assert conn.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0

    def test_releases_lease_when_done(self, conn):
        AprsCollector(conn, ListFrameSource([])).work()
        assert conn.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0

    def test_heartbeats_on_idle_ticks(self, conn):
        # A quiet band must not look like a dead collector.
        AprsCollector(conn, ListFrameSource([], idle_ticks=3), heartbeat_s=0).work()
        state = conn.execute(
            "SELECT state_json FROM collector_heartbeats WHERE collector='aprs'"
        ).fetchone()
        assert state is not None

    def test_stop_breaks_the_loop(self, conn):
        collector = AprsCollector(conn, ListFrameSource([b"x"] * 1000))
        collector.stop()
        assert collector.work() == 0


class TestKissTcpFrameSource:
    def _serve(self, blobs, port_holder, delay=0.01):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port_holder.append(srv.getsockname()[1])

        def run():
            client, _ = srv.accept()
            for blob in blobs:
                client.sendall(blob)
                time.sleep(delay)
            client.close()
            srv.close()

        threading.Thread(target=run, daemon=True).start()

    def test_yields_frames_across_chunk_boundaries(self):
        ax25 = encode_ui_frame("K6XYZ-9", "APRS", [], POS_INFO)
        wire = bytes([FEND, 0x00]) + ax25 + bytes([FEND])
        holder: list[int] = []
        self._serve([wire[:9], wire[9:]], holder)
        src = KissTcpFrameSource("127.0.0.1", holder[0], idle_timeout=0.1)
        frames = [f for f in src.frames() if f is not None]
        assert frames == [ax25]

    def test_connect_retry_gives_up(self):
        src = KissTcpFrameSource("127.0.0.1", 1, connect_timeout=0.3)
        with pytest.raises(RuntimeError, match="KISS"):
            next(src.frames())
