"""HF monitor: rotation, park/resume commands, spots landing, lease manners."""

import io
from datetime import UTC, datetime

import pytest

from shack_mcp.collectors.hfmonitor import HfMonitorCollector, rotation_band
from shack_mcp.commands.queue import enqueue
from shack_mcp.devices.leases import acquire
from shack_mcp.models import Spot, spot_id
from shack_mcp.store.db import connect, init_db

BOUNDARY = datetime(2026, 7, 7, 12, 0, 15, tzinfo=UTC)


class TestRotationPolicy:
    BANDS = ["40m", "20m", "10m"]

    def test_dwell_groups_slots(self):
        seq = [rotation_band(self.BANDS, i, dwell_slots=2) for i in range(8)]
        assert seq == ["40m", "40m", "20m", "20m", "10m", "10m", "40m", "40m"]

    def test_parked_overrides_everything(self):
        assert rotation_band(self.BANDS, 5, 2, parked="20m") == "20m"

    def test_empty_bands_rejected(self):
        with pytest.raises(ValueError):
            rotation_band([], 0, 2)


class FakeAudio:
    sample_rate = 12000

    def __init__(self, seconds: float):
        self._stream = io.BytesIO(b"\x01\x00" * int(seconds * self.sample_rate))

    def start(self):
        return self._stream

    def stop(self):
        pass


class SpotFactory:
    """Fake SlotDecoder: one unique spot per decoded slot."""

    mode = "ft8"
    slot_s = 15

    def __init__(self):
        self.n = 0
        self.dials: list[int] = []

    def decode(self, wav, dial_freq_hz, slot_utc):
        assert not wav.exists() or wav.stat().st_size > 0
        self.n += 1
        self.dials.append(dial_freq_hz)
        msg = f"CQ TEST{self.n} FN42"
        return [
            Spot(
                spot_id=spot_id("ft8", slot_utc, dial_freq_hz, msg),
                mode="ft8", slot_utc=slot_utc, band="20m",
                dial_freq_hz=dial_freq_hz, audio_freq_hz=1200, snr_db=-9.0,
                dt_s=0.1, message=msg, collector="hfmonitor",
            )
        ]


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "hf.db")
    init_db(c)
    yield c
    c.close()


def _collector(conn, tmp_path, decoder, audio_seconds, bands):
    """Audio runs dry on the last factory call, ending work() naturally."""
    schedule = list(audio_seconds)

    def factory(dial):
        return FakeAudio(schedule.pop(0) if schedule else 0.0)

    return HfMonitorCollector(
        conn, audio_factory=factory, decoder=decoder, bands=bands,
        dwell_slots=2, wav_dir=str(tmp_path / "slots"),
        now_fn=lambda: BOUNDARY,  # anchored on a boundary: no skip needed
    )


class TestCollector:
    def test_rotates_bands_and_inserts_spots(self, conn, tmp_path):
        decoder = SpotFactory()
        c = _collector(conn, tmp_path, decoder, [30.0, 30.0], ["20m", "40m"])
        inserted = c.work()  # 2 slots on 20m, 2 on 40m, then audio dies
        assert inserted == 4
        assert decoder.dials == [14_074_000, 14_074_000, 7_074_000, 7_074_000]
        assert conn.execute("SELECT COUNT(*) FROM spots").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0

    def test_slot_wavs_are_cleaned_up(self, conn, tmp_path):
        c = _collector(conn, tmp_path, SpotFactory(), [30.0], ["20m"])
        c.work()
        assert list((tmp_path / "slots").glob("*.wav")) == []

    def test_park_pins_the_band(self, conn, tmp_path):
        cid = enqueue(conn, "hfmonitor", "park_band", params={"band": "40m"},
                      now_fn=lambda: BOUNDARY)  # same clock as the collector
        decoder = SpotFactory()
        c = _collector(conn, tmp_path, decoder, [30.0, 30.0], ["20m", "40m"])
        c.work()
        assert set(decoder.dials) == {7_074_000}  # never left 40m
        assert conn.execute(
            "SELECT status FROM commands WHERE command_id=?", (cid,)
        ).fetchone()[0] == "done"

    def test_park_unknown_band_fails_command(self, conn, tmp_path):
        cid = enqueue(conn, "hfmonitor", "park_band", params={"band": "11m"},
                      now_fn=lambda: BOUNDARY)
        c = _collector(conn, tmp_path, SpotFactory(), [30.0], ["20m"])
        c.work()
        assert conn.execute(
            "SELECT status FROM commands WHERE command_id=?", (cid,)
        ).fetchone()[0] == "failed"

    def test_waits_when_outranked(self, conn, tmp_path):
        acquire(conn, "rtlsdr-0", owner="scheduler", priority=90)
        c = _collector(conn, tmp_path, SpotFactory(), [], ["20m"])
        c.sleep_fn = lambda _s: c.stop()
        assert c.work() == 0
        state = conn.execute(
            "SELECT state_json FROM collector_heartbeats WHERE collector='hfmonitor'"
        ).fetchone()[0]
        assert "waiting" in state
