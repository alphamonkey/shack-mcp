"""M3 CLI verbs: collect aprs (against a loopback TNC) and fixtures import."""

import json
import socket
import threading
from pathlib import Path

from shack_mcp.decode.ax25 import crc16_x25, encode_ui_frame
from shack_mcp.decode.kiss import FEND
from shack_mcp.main import cli
from shack_mcp.store.db import connect


def _fake_tnc(frames):
    """One-shot KISS TNC on a loopback port: send frames, hang up."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def run():
        client, _ = srv.accept()
        for f in frames:
            client.sendall(bytes([FEND, 0x00]) + f + bytes([FEND]))
        client.close()
        srv.close()

    threading.Thread(target=run, daemon=True).start()
    return port


def test_collect_aprs_from_external_tnc(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)  # keep load_config() away from the repo .env
    db = tmp_path / "s.db"
    frame = encode_ui_frame("K6TST-9", "APRS", [], b"!3745.60N/12226.90W>cli test")
    port = _fake_tnc([frame])

    rc = cli(["collect", "aprs", "--db", str(db), "--kiss", f"127.0.0.1:{port}"])
    assert rc == 0
    assert "1 new frames" in capsys.readouterr().out

    conn = connect(db)
    assert conn.execute("SELECT source_call FROM aprs_frames").fetchone() == ("K6TST-9",)
    conn.close()


def test_fixtures_import_writes_jsonl(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    frame = encode_ui_frame("W6PKT", "ID", [], b"Network Node (SKUNK)\r")
    fcs = crc16_x25(frame)
    dump = tmp_path / "old.packets"
    dump.write_bytes(frame + bytes([fcs & 0xFF, fcs >> 8]))

    out = tmp_path / "old.jsonl"
    rc = cli(["fixtures", "import", str(dump), "--out", str(out), "--spacing", "5"])
    assert rc == 0

    printed = capsys.readouterr().out
    assert "1 AX.25 frames recovered" in printed
    assert "callsigns" in printed  # the privacy nudge

    entries = [json.loads(line) for line in out.read_text().splitlines()]
    assert entries == [{"t_offset_s": 0.0, "tnc2": "W6PKT>ID:Network Node (SKUNK)\r"}]


def test_fixtures_import_default_output_uses_fixtures_dir(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SHACK_FIXTURES_DIR", str(tmp_path / "fx"))
    frame = encode_ui_frame("N6DEMO", "APRS", [], b">hi")
    fcs = crc16_x25(frame)
    dump = tmp_path / "capture.bin"
    dump.write_bytes(frame + bytes([fcs & 0xFF, fcs >> 8]))

    rc = cli(["fixtures", "import", str(dump)])
    assert rc == 0
    assert (tmp_path / "fx" / "aprs" / "capture.jsonl").exists()
