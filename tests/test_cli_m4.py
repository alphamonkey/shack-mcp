"""M4 CLI verbs: tles refresh (mocked network, politeness throttle) and passes."""

from pathlib import Path

import pytest

from shack_mcp.main import cli
from shack_mcp.store.db import connect

FIXTURE = Path(__file__).parent.parent / "fixtures" / "tle" / "amateur.tle"


@pytest.fixture()
def offline_celestrak(monkeypatch):
    calls = {"n": 0}

    def fake_fetch(group="amateur"):
        calls["n"] += 1
        return FIXTURE.read_text()

    monkeypatch.setattr("shack_mcp.sky.tle_source.fetch_tle_text", fake_fetch)
    return calls


def test_tles_refresh_stores_and_throttles(tmp_path, capsys, offline_celestrak, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "s.db"

    assert cli(["tles", "refresh", "--db", str(db)]) == 0
    assert "93 TLEs fetched, 93 new" in capsys.readouterr().out
    assert offline_celestrak["n"] == 1

    # Immediately again: politeness throttle, no second network call.
    assert cli(["tles", "refresh", "--db", str(db)]) == 0
    assert "be polite to Celestrak" in capsys.readouterr().out
    assert offline_celestrak["n"] == 1

    # --force overrides; idempotent store reports zero new rows.
    assert cli(["tles", "refresh", "--db", str(db), "--force"]) == 0
    assert "0 new" in capsys.readouterr().out
    assert offline_celestrak["n"] == 2


def test_passes_predicts_and_stores(tmp_path, capsys, offline_celestrak, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SHACK_LAT", "37.75")
    monkeypatch.setenv("SHACK_LON", "-122.45")
    db = tmp_path / "s.db"
    cli(["tles", "refresh", "--db", str(db)])
    capsys.readouterr()

    assert cli(["passes", "--db", str(db), "--sat", "iss", "--hours", "48"]) == 0
    out = capsys.readouterr().out
    assert "ISS (ZARYA)" in out
    assert "max el" in out

    conn = connect(db)
    stored = conn.execute("SELECT COUNT(*) FROM passes WHERE norad_id=25544").fetchone()[0]
    conn.close()
    assert stored > 0


def test_passes_ambiguous_sat_errors(tmp_path, capsys, offline_celestrak, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "s.db"
    cli(["tles", "refresh", "--db", str(db)])
    assert cli(["passes", "--db", str(db), "--sat", "ao-"]) == 1
    assert "matched" in capsys.readouterr().err
