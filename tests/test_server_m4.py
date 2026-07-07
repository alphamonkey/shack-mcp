"""M4 MCP surface: predict_passes tool + shack://satellites resource."""

import json
from pathlib import Path

import pytest

from shack_mcp.sky.tle_source import parse_tle, store_tles
from shack_mcp.store.db import connect, init_db

FIXTURE = Path(__file__).parent.parent / "fixtures" / "tle" / "amateur.tle"


@pytest.fixture()
def sky_db(tmp_path, monkeypatch):
    db = tmp_path / "sky.db"
    conn = connect(db)
    init_db(conn)
    store_tles(conn, parse_tle(FIXTURE.read_text()))
    conn.close()
    monkeypatch.setenv("SHACK_DB_PATH", str(db))
    monkeypatch.setenv("SHACK_LAT", "37.75")
    monkeypatch.setenv("SHACK_LON", "-122.45")
    monkeypatch.setenv("SHACK_ALT_M", "30")
    return db


def test_predict_passes_by_name_fragment(sky_db):
    from shack_mcp.server.app import predict_passes

    passes = predict_passes("iss", hours=24.0)
    assert passes
    p = passes[0]
    assert p["norad_id"] == 25544
    assert p["aos_utc"] < p["tca_utc"] < p["los_utc"]
    assert "tle_age_days" in p
    assert "doppler_hz" not in p  # only when a frequency is given


def test_predict_passes_surfaces_known_downlink(sky_db):
    # Field lesson (2026-07-07): a live ISS capture recorded 145.800 (voice)
    # instead of 145.825 (packet) because the docstring's example was the
    # only frequency in sight. The band plan knew better all along — now
    # the tool serves it.
    from shack_mcp.server.app import predict_passes

    p = predict_passes("iss", hours=24.0)[0]
    assert p["known_downlink_hz"] == 145_825_000


def test_predict_passes_with_doppler(sky_db):
    from shack_mcp.server.app import predict_passes

    p = predict_passes("25544", hours=24.0, freq_hz=145_800_000)[0]
    dop = p["doppler_hz"]
    assert dop["aos"] > 0 > dop["los"]  # tune high, ride down
    assert abs(dop["tca"]) < abs(dop["aos"])


def test_ambiguous_name_fails_with_candidates(sky_db):
    from shack_mcp.server.app import predict_passes

    with pytest.raises(ValueError, match="ambiguous"):
        predict_passes("ao-", hours=24.0)


def test_unknown_satellite_mentions_refresh(sky_db):
    from shack_mcp.server.app import predict_passes

    with pytest.raises(ValueError, match="tles refresh"):
        predict_passes("sputnik-1957", hours=24.0)


def test_satellites_resource(sky_db):
    from shack_mcp.server.app import satellites_resource

    doc = json.loads(satellites_resource())
    assert doc["count"] == 93
    names = {s["name"] for s in doc["satellites"]}
    assert "ISS (ZARYA)" in names
    assert all("tle_age_days" in s for s in doc["satellites"])
