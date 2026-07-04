"""The AudioCapture seam: anything that can produce a demodulated audio stream.

Implementations are subprocess adapters (rtl_fm today; hackrf/rx_fm are
roadmap adapters that slot in here without touching the decode chain).
`start()` returns a readable byte stream of 16-bit mono PCM at
`sample_rate` — exactly what direwolf's stdin wants.
"""

from typing import IO, Protocol


class AudioCapture(Protocol):
    sample_rate: int

    def start(self) -> IO[bytes]: ...

    def stop(self) -> None: ...
