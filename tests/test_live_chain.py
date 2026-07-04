"""End-to-end proof of the live chain with zero RF.

gen_packets (ships with direwolf) synthesizes real AFSK1200 audio from TNC2
text; we pipe that PCM into a real direwolf via the same DirewolfDecoder the
daemon uses, consume its KISS TCP port through KissTcpFrameSource, and land
rows in SQLite through AprsCollector. Only the antenna is missing.

Skipped when direwolf/gen_packets aren't installed (CI without apt setup).
"""

import os
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path

import pytest

from shack_mcp.collectors.aprs import AprsCollector, KissTcpFrameSource
from shack_mcp.decode.direwolf import DirewolfDecoder
from shack_mcp.store.db import connect, init_db

pytestmark = pytest.mark.skipif(
    not (shutil.which("direwolf") and shutil.which("gen_packets")),
    reason="direwolf + gen_packets not installed",
)

SAMPLE_RATE = 24000
PACKETS = [
    "K6TST-9>APDW17,WIDE1-1:!3745.60N/12226.90W>full chain test",
    "N6DEMO>APDW17:>hello from gen_packets",
]


class PcmPipeCapture:
    """AudioCapture double: feeds pre-rendered PCM down a pipe, but only after
    the KISS client has attached — otherwise direwolf decodes into the void
    before anyone is listening."""

    sample_rate = SAMPLE_RATE

    def __init__(self, pcm: bytes, gate: threading.Event):
        self.pcm = pcm
        self.gate = gate
        self._writer: threading.Thread | None = None

    def start(self):
        read_fd, write_fd = os.pipe()

        def pump():
            self.gate.wait(timeout=15)
            with open(write_fd, "wb") as w:
                w.write(self.pcm)
                # Trailing silence + a beat before EOF: direwolf processes
                # file-fed audio faster than realtime, and a frame ending at
                # the last sample can die undelivered when stdin closes.
                w.write(b"\x00" * (SAMPLE_RATE * 2))  # 1 s of 16-bit silence
                w.flush()
                time.sleep(0.5)
            # closing the pipe = end of audio = direwolf exits cleanly

        self._writer = threading.Thread(target=pump, daemon=True)
        self._writer.start()
        return open(read_fd, "rb")

    def stop(self):
        if self._writer is not None:
            self._writer.join(timeout=15)


class SignallingKissSource(KissTcpFrameSource):
    def __init__(self, gate: threading.Event, **kw):
        super().__init__(**kw)
        self.gate = gate

    def _connect(self):
        sock = super()._connect()
        self.gate.set()
        return sock

def _render_pcm(tmp_path: Path) -> bytes:
    msgs = tmp_path / "packets.txt"
    msgs.write_text("\n".join(PACKETS) + "\n")
    wav = tmp_path / "packets.wav"
    subprocess.run(
        ["gen_packets", "-r", str(SAMPLE_RATE), "-a", "100", "-o", str(wav), str(msgs)],
        check=True,
        capture_output=True,
    )
    with wave.open(str(wav)) as w:
        assert w.getframerate() == SAMPLE_RATE
        return w.readframes(w.getnframes())


def _free_port() -> int:
    # direwolf 1.7 only accepts KISS ports 1024-49151; the kernel's ephemeral
    # range (what bind(0) returns) sits above that.
    import random
    import socket

    for _ in range(50):
        port = random.randint(20000, 49000)
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port found")


def test_audio_to_database(tmp_path):
    conn = connect(tmp_path / "chain.db")
    init_db(conn)
    gate = threading.Event()
    port = _free_port()

    decoder = DirewolfDecoder(
        audio=PcmPipeCapture(_render_pcm(tmp_path), gate), kiss_port=port
    )
    source = SignallingKissSource(
        gate, host="127.0.0.1", port=port, connect_timeout=15, idle_timeout=0.5
    )
    inserted = AprsCollector(conn, source, decoder=decoder).work()

    assert inserted == 2
    calls = {
        r[0] for r in conn.execute("SELECT source_call FROM aprs_frames").fetchall()
    }
    assert calls == {"K6TST-9", "N6DEMO"}
    raw = conn.execute(
        "SELECT raw_hex FROM aprs_frames WHERE source_call='K6TST-9'"
    ).fetchone()[0]
    assert raw  # the actual off-air (well, off-pipe) AX.25 bytes came along
    conn.close()
