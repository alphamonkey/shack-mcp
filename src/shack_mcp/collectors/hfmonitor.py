"""HF band monitor: rotate through FT8 dials, decode every slot, store spots.

The rotation policy is a pure function (challenge c06 rebuilds it): walk
the band list, dwell N slots per band, unless the operator parked a band —
parked means "stay here until resume_rotation". Park/resume arrive as
commands (target 'hfmonitor') from the MCP server, claimed between slots.

This collector runs at the bottom of the priority ladder (hf_rotation=30):
everyone may preempt it, it preempts nobody. Retuning to the next band is
the one legitimate reason to respawn rtl_fm; within a dwell the stream
runs continuously and WavSlicer cuts it (Lesson 06: never respawn per
slot).
"""

import time
from datetime import UTC, datetime
from typing import Callable

from shack_mcp.bandplan import FT8_DIAL_HZ, ft8_bands
from shack_mcp.collectors.base import Collector
from shack_mcp.commands.queue import claim_next, finish
from shack_mcp.devices.leases import (
    PRIORITY,
    acquire,
    ensure_device,
    preempt_requested,
    release,
    touch,
)
from shack_mcp.radio.wavslice import WavSlicer
from shack_mcp.store.db import insert_spot

DEFAULT_DEVICE = "rtlsdr-0"
DWELL_SLOTS = 8  # 8 x 15 s = two minutes per band before rotating


def rotation_band(
    bands: list[str], slot_index: int, dwell_slots: int, parked: str | None = None
) -> str:
    """Which band to listen on for this slot. Pure — challenge c06b."""
    if parked is not None:
        return parked
    if not bands:
        raise ValueError("no bands to rotate through")
    return bands[(slot_index // dwell_slots) % len(bands)]


class HfMonitorCollector(Collector):
    name = "hfmonitor"

    def __init__(
        self,
        conn,
        audio_factory: Callable[[int], "AudioCapture"],
        decoder,  # SlotDecoder
        device_id: str = DEFAULT_DEVICE,
        bands: list[str] | None = None,
        dwell_slots: int = DWELL_SLOTS,
        wav_dir: str = "captures/slots",
        keep_wavs: bool = False,
        wait_poll_s: float = 2.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        super().__init__(conn)
        self.audio_factory = audio_factory
        self.decoder = decoder
        self.device_id = device_id
        self.bands = bands if bands is not None else ft8_bands()
        self.dwell_slots = dwell_slots
        self.wav_dir = wav_dir
        self.keep_wavs = keep_wavs
        self.wait_poll_s = wait_poll_s
        self.sleep_fn = sleep_fn
        self.now_fn = now_fn
        self.parked: str | None = None

    def work(self) -> int:
        ensure_device(self.conn, self.device_id, driver="rtlsdr")
        inserted = 0
        slot_index = 0
        while not self._stop:
            self._process_commands()
            band = rotation_band(self.bands, slot_index, self.dwell_slots, self.parked)
            dial = FT8_DIAL_HZ[band]

            if not acquire(self.conn, self.device_id, owner=self.name,
                           priority=PRIORITY["hf_rotation"]):
                self.heartbeat({"phase": "waiting", "band": band})
                self.sleep_fn(self.wait_poll_s)
                continue

            slicer = WavSlicer(
                self.audio_factory(dial), self.wav_dir, self.decoder.slot_s,
                label=f"{band}_{self.decoder.mode}", now_fn=self.now_fn,
            )
            dwell_done = 0
            interrupted = False
            try:
                for slot_utc, wav in slicer.slots():
                    for spot in self.decoder.decode(wav, dial, slot_utc):
                        if insert_spot(self.conn, spot):
                            inserted += 1
                    if not self.keep_wavs:
                        wav.unlink(missing_ok=True)
                    self.heartbeat({"phase": "listening", "band": band,
                                    "parked": self.parked, "inserted": inserted})
                    touch(self.conn, self.device_id, owner=self.name)
                    slot_index += 1
                    dwell_done += 1
                    if (
                        self._stop
                        or dwell_done >= self.dwell_slots
                        or preempt_requested(self.conn, self.device_id, owner=self.name)
                        or self._command_pending()
                    ):
                        interrupted = True
                        break
            finally:
                release(self.conn, self.device_id, owner=self.name)
            if not interrupted and not self._stop:
                break  # audio stream died for real; systemd restarts us
        return inserted

    def _command_pending(self) -> bool:
        return (
            self.conn.execute(
                "SELECT COUNT(*) FROM commands WHERE target = ? AND status = 'pending'",
                (self.name,),
            ).fetchone()[0]
            > 0
        )

    def _process_commands(self) -> None:
        while (cmd := claim_next(self.conn, self.name, now_fn=self.now_fn)) is not None:
            if cmd["verb"] == "park_band":
                band = cmd["params"].get("band")
                if band in self.bands:
                    self.parked = band
                    finish(self.conn, cmd["command_id"], "done", {"parked": band})
                else:
                    finish(self.conn, cmd["command_id"], "failed",
                           {"error": f"unknown band {band!r}; have {self.bands}"})
            elif cmd["verb"] == "resume_rotation":
                self.parked = None
                finish(self.conn, cmd["command_id"], "done", {"parked": None})
            else:
                finish(self.conn, cmd["command_id"], "failed",
                       {"error": f"unknown verb {cmd['verb']!r}"})


def make_hfmonitor_collector(conn, cfg) -> HfMonitorCollector:
    """Production wiring: rtl_fm in USB mode at 12 kHz, FT8 decoding."""
    from shack_mcp.decode.jt9 import Jt9Decoder
    from shack_mcp.radio.rtlfm import RtlFmCapture

    return HfMonitorCollector(
        conn,
        audio_factory=lambda dial: RtlFmCapture(
            freq_hz=dial, sample_rate=12000, mode="usb",
            serial=cfg.rtlsdr_serial, ppm=cfg.rtlsdr_ppm,
        ),
        decoder=Jt9Decoder(),
        wav_dir=f"{cfg.wav_dir}/slots",
    )
