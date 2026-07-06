"""Configuration: everything tunable comes from the environment, in one place.

`Config.from_env()` accepts an explicit mapping for tests; production callers
use `load_config()`, which reads `.env` (python-dotenv) then the process env.
"""

import os
from dataclasses import dataclass
from typing import Mapping

from dotenv import load_dotenv

MODES = ("replay", "live")


@dataclass(frozen=True, slots=True)
class Config:
    mode: str
    db_path: str
    grid: str
    lat: float
    lon: float
    alt_m: float
    replay_speed: float
    fixtures_dir: str
    rtlsdr_serial: str
    rtlsdr_ppm: int
    aprs_freq_hz: int
    kiss_port: int
    wav_dir: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Config":
        mode = env.get("SHACK_MODE", "replay")
        if mode not in MODES:
            raise ValueError(f"SHACK_MODE must be one of {MODES}, got {mode!r}")
        return cls(
            mode=mode,
            db_path=env.get("SHACK_DB_PATH", "shack.db"),
            grid=env.get("SHACK_GRID", "CM87xx"),
            lat=float(env.get("SHACK_LAT", "37.75")),
            lon=float(env.get("SHACK_LON", "-122.45")),
            alt_m=float(env.get("SHACK_ALT_M", "30")),
            replay_speed=float(env.get("SHACK_REPLAY_SPEED", "60")),
            fixtures_dir=env.get("SHACK_FIXTURES_DIR", "fixtures"),
            rtlsdr_serial=env.get("SHACK_RTLSDR_SERIAL", "00000001"),
            rtlsdr_ppm=int(env.get("SHACK_RTLSDR_PPM", "0")),
            aprs_freq_hz=int(env.get("SHACK_APRS_FREQ_HZ", "144390000")),
            kiss_port=int(env.get("SHACK_KISS_PORT", "8001")),
            wav_dir=env.get("SHACK_WAV_DIR", "captures"),
        )


def load_config() -> Config:
    """Load .env into the process env, then build Config from it."""
    load_dotenv()
    return Config.from_env(os.environ)
