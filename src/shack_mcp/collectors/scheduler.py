"""The scheduler collector: executes commands and scheduled captures.

This is the daemon that makes the MCP server's writes mean something:
tools insert `commands`/`captures` rows; this loop claims and fulfills
them. It is also the highest-priority radio user — when a capture comes
due it requests the device lease (leaving a preemption note for whoever
holds it), records, releases, and the ambient listener reclaims.

Design choices worth reading twice:
- One capture at a time, held synchronously: there is one dongle, so
  concurrency here would be theater.
- A capture whose window has fully passed is marked failed("missed"),
  never recorded late — a recording of empty sky labeled with a pass_id
  is worse than an honest failure.
- refresh_tles runs here, not in the MCP server: the server must stay
  a pure reader (plus commands/captures), and TLE fetching needs network.
"""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable

from shack_mcp.collectors.base import Collector
from shack_mcp.commands.captures import due_captures, mark_capture
from shack_mcp.commands.queue import claim_next, expire_stale, finish
from shack_mcp.devices.leases import acquire, ensure_device, release, touch
from shack_mcp.radio.capture import AudioCapture
from shack_mcp.radio.recorder import record_wav

DEFAULT_DEVICE = "rtlsdr-0"
CAPTURE_LEAD_S = 30.0  # lease negotiation + USB re-open + rtl_fm spin-up budget


class SchedulerCollector(Collector):
    name = "scheduler"

    def __init__(
        self,
        conn,
        audio_factory: Callable[[int], AudioCapture] | None = None,
        device_id: str = DEFAULT_DEVICE,
        wav_dir: str | Path = "captures",
        tick_s: float = 1.0,
        capture_lead_s: float = CAPTURE_LEAD_S,
        sleep_fn: Callable[[float], None] = time.sleep,
        now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
        fetch_tles_fn: Callable[[str], str] | None = None,
    ):
        super().__init__(conn)
        self.audio_factory = audio_factory
        self.device_id = device_id
        self.wav_dir = Path(wav_dir)
        self.tick_s = tick_s
        self.capture_lead_s = capture_lead_s
        self.sleep_fn = sleep_fn
        self.now_fn = now_fn
        self.fetch_tles_fn = fetch_tles_fn
        self.completed = 0

    def work(self) -> int:
        ensure_device(self.conn, self.device_id, driver="rtlsdr")
        while not self._stop:
            self.tick()
            self.sleep_fn(self.tick_s)
        return self.completed

    def tick(self) -> None:
        """One scheduler pass — separated from work() so tests drive time."""
        self.heartbeat({"phase": "tick", "completed": self.completed})
        expire_stale(self.conn, now_fn=self.now_fn)
        self._run_commands()
        self._run_due_captures()

    # -- commands ---------------------------------------------------------

    def _run_commands(self) -> None:
        while (cmd := claim_next(self.conn, self.name, now_fn=self.now_fn)) is not None:
            try:
                if cmd["verb"] == "refresh_tles":
                    result = self._refresh_tles(cmd["params"].get("group", "amateur"))
                    finish(self.conn, cmd["command_id"], "done", result)
                    self.completed += 1
                else:
                    finish(self.conn, cmd["command_id"], "failed",
                           {"error": f"unknown verb {cmd['verb']!r}"})
            except Exception as exc:  # a bad command must not kill the daemon
                finish(self.conn, cmd["command_id"], "failed", {"error": str(exc)})

    def _refresh_tles(self, group: str) -> dict:
        from shack_mcp.sky.tle_source import fetch_tle_text, parse_tle, store_tles

        fetch = self.fetch_tles_fn or fetch_tle_text
        tles = parse_tle(fetch(group))
        return {"group": group, "fetched": len(tles), "new": store_tles(self.conn, tles)}

    # -- captures ---------------------------------------------------------

    def _run_due_captures(self) -> None:
        for cap in due_captures(self.conn, now_fn=self.now_fn, lead_s=self.capture_lead_s):
            if self._stop:
                return
            start = datetime.fromisoformat(cap["scheduled_start"])
            if self.now_fn() > start + timedelta(seconds=cap["duration_s"]):
                mark_capture(self.conn, cap["capture_id"], "failed",
                             error="missed: window passed before device/scheduler was ready",
                             now_fn=self.now_fn)
                continue
            if not acquire(self.conn, self.device_id, owner=self.name,
                           priority=cap["priority"], now_fn=self.now_fn):
                continue  # preempt note left; the holder will yield — retry next tick
            try:
                self._record(cap, start)
            finally:
                release(self.conn, self.device_id, owner=self.name)

    def _record(self, cap: dict, start: datetime) -> None:
        while self.now_fn() < start and not self._stop:
            self.heartbeat({"phase": "armed", "capture": cap["capture_id"]})
            touch(self.conn, self.device_id, owner=self.name)
            remaining = (start - self.now_fn()).total_seconds()
            self.sleep_fn(min(self.tick_s, max(remaining, 0.01)))
        if self._stop:
            return

        mark_capture(self.conn, cap["capture_id"], "recording", now_fn=self.now_fn)
        path = self.wav_dir / f"{cap['capture_id']}.wav"

        def beat(seconds_done: float) -> None:
            self.heartbeat({"phase": "recording", "capture": cap["capture_id"],
                            "seconds": round(seconds_done, 1)})
            touch(self.conn, self.device_id, owner=self.name)

        try:
            audio = self.audio_factory(cap["freq_hz"])
            got = record_wav(audio, path, duration_s=cap["duration_s"],
                             heartbeat_fn=beat, should_stop=lambda: self._stop)
            mark_capture(self.conn, cap["capture_id"], "done",
                         wav_path=str(path), now_fn=self.now_fn)
            self.completed += 1
        except Exception as exc:
            mark_capture(self.conn, cap["capture_id"], "failed",
                         error=str(exc), now_fn=self.now_fn)


def make_scheduler_collector(conn, cfg) -> SchedulerCollector:
    """Production wiring: rtl_fm tuned per-capture, WAVs in cfg.wav_dir."""
    from shack_mcp.radio.rtlfm import RtlFmCapture

    return SchedulerCollector(
        conn,
        audio_factory=lambda freq_hz: RtlFmCapture(
            freq_hz=freq_hz, serial=cfg.rtlsdr_serial, ppm=cfg.rtlsdr_ppm
        ),
        wav_dir=cfg.wav_dir,
    )
