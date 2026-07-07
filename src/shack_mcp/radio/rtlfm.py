"""rtl_fm subprocess adapter — the first AudioCapture implementation.

rtl_fm demodulates NBFM on the dongle side of the seam and writes raw
16-bit mono PCM to stdout; we hand that pipe straight to direwolf. One
process boundary, zero Python in the sample path.
"""

import subprocess
from typing import IO


class RtlFmCapture:
    def __init__(
        self,
        freq_hz: int,
        sample_rate: int = 24000,
        serial: str | None = None,
        ppm: int = 0,
        mode: str = "fm",  # "usb" for HF digital modes (M6)
        executable: str = "rtl_fm",
    ):
        self.freq_hz = freq_hz
        self.sample_rate = sample_rate
        self.serial = serial
        self.ppm = ppm
        self.mode = mode
        self.executable = executable
        self._proc: subprocess.Popen | None = None

    def argv(self) -> list[str]:
        argv = [
            self.executable,
            "-f", str(self.freq_hz),
            "-M", self.mode,
            "-s", str(self.sample_rate),
        ]
        if self.serial:
            argv += ["-d", self.serial]  # librtlsdr matches serial or index
        if self.ppm:
            argv += ["-p", str(self.ppm)]
        return argv + ["-"]

    def start(self) -> IO[bytes]:
        self._proc = subprocess.Popen(self.argv(), stdout=subprocess.PIPE)
        assert self._proc.stdout is not None
        return self._proc.stdout

    def stop(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            self._proc.wait(timeout=5)
            self._proc = None
