"""CLI: `shack db init` creates the schema; `shack status` reads it back."""

from shack_mcp import __version__
from shack_mcp.main import cli


def test_version_prints_package_version(capsys):
    rc = cli(["version"])
    assert rc == 0
    assert __version__ in capsys.readouterr().out


def test_db_init_creates_schema(tmp_path):
    db = tmp_path / "shack.db"
    rc = cli(["db", "init", "--db", str(db)])
    assert rc == 0
    assert db.exists()


def test_db_init_is_idempotent(tmp_path):
    db = tmp_path / "shack.db"
    assert cli(["db", "init", "--db", str(db)]) == 0
    assert cli(["db", "init", "--db", str(db)]) == 0


def test_status_on_empty_shack(tmp_path, capsys):
    db = tmp_path / "shack.db"
    cli(["db", "init", "--db", str(db)])
    rc = cli(["status", "--db", str(db)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "aprs_frames" in out
    assert "collectors" in out.lower()


def test_status_missing_db_fails_cleanly(tmp_path, capsys):
    rc = cli(["status", "--db", str(tmp_path / "nope.db")])
    assert rc == 1
    assert "shack db init" in capsys.readouterr().err
