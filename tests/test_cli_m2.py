"""M2 CLI verbs: collect replay and demo."""

from pathlib import Path

from shack_mcp.main import cli

FIXTURE = Path(__file__).parent.parent / "fixtures" / "aprs" / "bay_hour.jsonl"


def test_collect_replay_populates_db(tmp_path, capsys):
    db = tmp_path / "s.db"
    cli(["db", "init", "--db", str(db)])
    rc = cli(
        ["collect", "replay", "--db", str(db), "--fixture", str(FIXTURE), "--speed", "0"]
    )
    assert rc == 0
    assert "18" in capsys.readouterr().out


def test_demo_prepares_db_and_prints_client_setup(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SHACK_DB_PATH", str(tmp_path / "demo.db"))
    rc = cli(["demo", "--fixture", str(FIXTURE)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "claude mcp add" in out
    assert "claude_desktop_config.json" in out
