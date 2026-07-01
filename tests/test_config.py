"""Config: everything tunable comes from the environment, one place, typed."""

import pytest

from shack_mcp.config import Config


def test_defaults_are_replay_mode():
    cfg = Config.from_env({})
    assert cfg.mode == "replay"
    assert cfg.db_path == "shack.db"
    assert cfg.replay_speed == 60.0


def test_reads_station_location():
    cfg = Config.from_env(
        {"SHACK_LAT": "37.75", "SHACK_LON": "-122.45", "SHACK_ALT_M": "30"}
    )
    assert cfg.lat == pytest.approx(37.75)
    assert cfg.lon == pytest.approx(-122.45)
    assert cfg.alt_m == pytest.approx(30.0)


def test_invalid_mode_rejected():
    with pytest.raises(ValueError, match="SHACK_MODE"):
        Config.from_env({"SHACK_MODE": "yolo"})


def test_replay_speed_zero_means_instant():
    cfg = Config.from_env({"SHACK_REPLAY_SPEED": "0"})
    assert cfg.replay_speed == 0.0
