"""WSPR decoding via wsprd, behind the same SlotDecoder seam as jt9.

wsprd wants the dial frequency in MHz and prints one line per decode:

    0002 -21  0.4  14.097045  0  K1ABC FN42 37

columns: HHMM, SNR dB, DT s, absolute RF MHz, drift Hz/min, call, grid,
dBm. Note wsprd reports the *absolute* frequency — audio offset is
derived by subtracting the dial. The stored message is synthesized as
"CALL GRID DBM" (wsprd has no free-text message concept).
"""

import subprocess
from datetime import datetime
from pathlib import Path

from shack_mcp.bandplan import band_for_freq
from shack_mcp.models import Spot, spot_id


def parse_wsprd(
    text: str, dial_freq_hz: int, slot_utc: datetime, collector: str = "hfmonitor"
) -> list[Spot]:
    band = band_for_freq(dial_freq_hz)
    spots = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 8:
            continue
        try:
            snr = float(parts[1])
            dt = float(parts[2])
            rf_hz = round(float(parts[3]) * 1e6)
        except ValueError:
            continue
        call, grid, dbm = parts[5], parts[6], parts[7]
        message = f"{call} {grid} {dbm}"
        spots.append(
            Spot(
                spot_id=spot_id("wspr", slot_utc, dial_freq_hz, message),
                mode="wspr",
                slot_utc=slot_utc,
                band=band,
                dial_freq_hz=dial_freq_hz,
                audio_freq_hz=rf_hz - dial_freq_hz,
                snr_db=snr,
                dt_s=dt,
                message=message,
                collector=collector,
                de_call=call,
                grid=grid,
            )
        )
    return spots


class WsprdDecoder:
    mode = "wspr"
    slot_s = 120

    def __init__(self, executable: str = "wsprd", run_fn=subprocess.run):
        self.executable = executable
        self.run_fn = run_fn

    def argv(self, wav: Path, dial_freq_hz: int) -> list[str]:
        return [self.executable, "-f", f"{dial_freq_hz / 1e6:.6f}", str(wav)]

    def decode(self, wav: Path, dial_freq_hz: int, slot_utc: datetime) -> list[Spot]:
        res = self.run_fn(
            self.argv(wav, dial_freq_hz),
            capture_output=True, text=True, timeout=self.slot_s,
        )
        return parse_wsprd(res.stdout, dial_freq_hz, slot_utc)
