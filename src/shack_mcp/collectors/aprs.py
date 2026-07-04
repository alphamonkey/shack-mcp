"""Live APRS collector: KISS TCP -> AX.25 -> TNC2 -> the same parser as replay.

The chain direwolf gives us is already demodulated and error-checked; our
job is framing and bookkeeping. A FrameSource yields AX.25 frames — plus
None "idle ticks" so a quiet band still heartbeats (a silent frequency and
a dead collector must not look alike in shack://status).

The collector holds the device lease for its whole run: the dongle can
serve one master at a time, and M5's scheduler will use exactly this lease
to negotiate it away for satellite passes.
"""

import socket
import time
from dataclasses import replace
from datetime import UTC, datetime
from typing import Callable, Iterator, Protocol

from shack_mcp.collectors.base import Collector
from shack_mcp.decode.aprs import parse_tnc2
from shack_mcp.decode.ax25 import ax25_to_tnc2
from shack_mcp.decode.kiss import KissDeframer
from shack_mcp.devices.leases import acquire, ensure_device, release, touch
from shack_mcp.store.db import insert_frame

DEFAULT_DEVICE = "rtlsdr-0"
HEARTBEAT_S = 15


class FrameSource(Protocol):
    def frames(self) -> Iterator[bytes | None]: ...


class KissTcpFrameSource:
    """Connects to a KISS TNC (direwolf, or any other) and yields AX.25 frames.

    Yields None about once per idle_timeout when nothing is heard, so the
    consumer can heartbeat. Retries the initial connect: we usually race
    direwolf's startup.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8001,
        connect_timeout: float = 10.0,
        idle_timeout: float = 1.0,
    ):
        self.host = host
        self.port = port
        self.connect_timeout = connect_timeout
        self.idle_timeout = idle_timeout

    def _connect(self) -> socket.socket:
        deadline = time.monotonic() + self.connect_timeout
        while True:
            try:
                return socket.create_connection((self.host, self.port), timeout=2.0)
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"no KISS TNC answering at {self.host}:{self.port}"
                    ) from None
                time.sleep(0.2)

    def frames(self) -> Iterator[bytes | None]:
        sock = self._connect()
        sock.settimeout(self.idle_timeout)
        deframer = KissDeframer()
        try:
            while True:
                try:
                    chunk = sock.recv(4096)
                except TimeoutError:
                    yield None
                    continue
                if not chunk:
                    return  # TNC closed the connection
                yield from deframer.feed(chunk)
        finally:
            sock.close()


class AprsCollector(Collector):
    name = "aprs"

    def __init__(
        self,
        conn,
        frame_source: FrameSource,
        decoder=None,  # optional DirewolfDecoder; None when using an external TNC
        device_id: str = DEFAULT_DEVICE,
        heartbeat_s: float = HEARTBEAT_S,
        now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        super().__init__(conn)
        self.frame_source = frame_source
        self.decoder = decoder
        self.device_id = device_id
        self.heartbeat_s = heartbeat_s
        self.now_fn = now_fn

    def work(self) -> int:
        ensure_device(self.conn, self.device_id, driver="rtlsdr")
        if not acquire(self.conn, self.device_id, owner=self.name):
            holder = self.conn.execute(
                "SELECT owner FROM leases WHERE device_id = ?", (self.device_id,)
            ).fetchone()[0]
            raise RuntimeError(f"{self.device_id} is leased by {holder!r}")

        if self.decoder is not None:
            self.decoder.start()
        inserted = seen = 0
        last_beat = 0.0
        try:
            for ax25 in self.frame_source.frames():
                if self._stop:
                    break
                if ax25 is not None:
                    seen += 1
                    frame = self._to_frame(ax25)
                    if frame is not None and insert_frame(self.conn, frame):
                        inserted += 1
                if time.monotonic() - last_beat >= self.heartbeat_s:
                    self.heartbeat({"phase": "listening", "seen": seen, "inserted": inserted})
                    touch(self.conn, self.device_id, owner=self.name)
                    last_beat = time.monotonic()
        finally:
            if self.decoder is not None:
                self.decoder.stop()
            release(self.conn, self.device_id, owner=self.name)
        return inserted

    def _to_frame(self, ax25: bytes):
        tnc2 = ax25_to_tnc2(ax25)
        if tnc2 is None:
            return None  # NET/ROM, connected-mode, or mangled — not APRS
        frame = parse_tnc2(tnc2, received_at=self.now_fn(), collector=self.name)
        if frame is None:
            return None
        return replace(frame, raw_hex=ax25.hex())


def make_aprs_collector(conn, cfg, kiss: str | None = None) -> AprsCollector:
    """Wire the live chain, or attach to an external KISS TNC.

    kiss="host:port" skips rtl_fm/direwolf entirely — any KISS-speaking TNC
    (hardware TNC, another direwolf, kissattach) can feed the collector.
    """
    if kiss is not None:
        host, _, port = kiss.partition(":")
        source = KissTcpFrameSource(host or "127.0.0.1", int(port or 8001))
        return AprsCollector(conn, source)

    from shack_mcp.decode.direwolf import DirewolfDecoder
    from shack_mcp.radio.rtlfm import RtlFmCapture

    audio = RtlFmCapture(
        freq_hz=cfg.aprs_freq_hz, serial=cfg.rtlsdr_serial, ppm=cfg.rtlsdr_ppm
    )
    decoder = DirewolfDecoder(audio, kiss_port=cfg.kiss_port)
    source = KissTcpFrameSource("127.0.0.1", cfg.kiss_port)
    return AprsCollector(conn, source, decoder=decoder)
