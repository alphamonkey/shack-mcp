"""FT8 decoding via wsjtx's jt9 CLI, behind the SlotDecoder seam.

jt9 reads a slot-aligned 12 kHz WAV and prints one line per decode:

    000015  -9  0.2 1204 ~  CQ W1ABC FN42

columns: HHMMSS, SNR dB, DT seconds, audio Hz, mode char, message. The
parser is a pure function (tested without wsjtx installed); the adapter
adds only argv + subprocess. Timeout equals the slot length — a decode
that outlasts its slot is already useless (design risk #3: this laptop
must decode in < 15 s wall time, verify when wsjtx lands).
"""

import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Protocol

from shack_mcp.bandplan import band_for_freq
from shack_mcp.models import Spot, spot_id

_LINE = re.compile(r"^\d{6}\s+(-?\d+)\s+(-?\d+\.\d+)\s+(\d+)\s+\S\s+(.+?)\s*$")
_CALL = re.compile(r"(?:[A-Z0-9]+/)?[A-Z0-9]{1,3}[0-9][A-Z]{1,4}(?:/[A-Z0-9]+)?")
_GRID = re.compile(r"[A-R]{2}[0-9]{2}(?:[a-x]{2})?")


class SlotDecoder(Protocol):
    mode: str
    slot_s: int

    def decode(
        self, wav: Path, dial_freq_hz: int, slot_utc: datetime
    ) -> list[Spot]: ...


def extract_call_grid(message: str) -> tuple[str | None, str | None]:
    """Best-effort sender callsign + grid from an FT8 message.

    In standard messages the sender is the last callsign-shaped token
    ("CQ W1ABC FN42" -> W1ABC; "W1ABC K6XYZ R-07" -> K6XYZ); a grid, when
    present, is the token after it. Heuristic by design — hashed calls
    (<...>) and free text stay None, and that's fine: the full message is
    always stored.
    """
    tokens = message.split()
    call = None
    grid = None
    for i, tok in enumerate(tokens):
        if _CALL.fullmatch(tok):
            call = tok
            grid = None
            nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
            # RR73 is grid-*shaped* by design (a deliberately unreachable
            # square) but is a sign-off, not a locator. WSJT-X special-cases
            # it; so must anyone parsing FT8 messages.
            if nxt != "RR73" and _GRID.fullmatch(nxt):
                grid = nxt
    return call, grid


def parse_jt9(
    text: str, dial_freq_hz: int, slot_utc: datetime, collector: str = "hfmonitor"
) -> list[Spot]:
    band = band_for_freq(dial_freq_hz)
    spots = []
    for line in text.splitlines():
        m = _LINE.match(line.strip())
        if m is None:
            continue
        snr, dt, audio_hz, message = m.groups()
        de_call, grid = extract_call_grid(message)
        spots.append(
            Spot(
                spot_id=spot_id("ft8", slot_utc, dial_freq_hz, message),
                mode="ft8",
                slot_utc=slot_utc,
                band=band,
                dial_freq_hz=dial_freq_hz,
                audio_freq_hz=int(audio_hz),
                snr_db=float(snr),
                dt_s=float(dt),
                message=message,
                collector=collector,
                de_call=de_call,
                grid=grid,
            )
        )
    return spots


class Jt9Decoder:
    mode = "ft8"
    slot_s = 15

    def __init__(self, executable: str = "jt9", run_fn=subprocess.run):
        self.executable = executable
        self.run_fn = run_fn

    def argv(self, wav: Path) -> list[str]:
        return [self.executable, "--ft8", "-d", "2", str(wav)]

    def decode(self, wav: Path, dial_freq_hz: int, slot_utc: datetime) -> list[Spot]:
        res = self.run_fn(
            self.argv(wav), capture_output=True, text=True, timeout=self.slot_s
        )
        return parse_jt9(res.stdout, dial_freq_hz, slot_utc)
