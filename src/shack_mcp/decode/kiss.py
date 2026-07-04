"""KISS framing: the wire format direwolf serves on TCP port 8001.

KISS (1987, and still everywhere) is byte-stuffing at its simplest: frames
are delimited by FEND (0xC0); a literal 0xC0 inside a frame becomes
FESC TFEND, a literal FESC becomes FESC TFESC. The first byte inside each
frame is port/command — high nibble TNC port, low nibble command, where
command 0 means "this is a received data frame" and everything else is
TNC configuration chatter we don't want.

The deframer is stateful because TCP hands you arbitrary chunks: a frame
can be split anywhere, including mid-escape. See Lesson 03.
"""

FEND = 0xC0
FESC = 0xDB
TFEND = 0xDC
TFESC = 0xDD

CMD_DATA = 0x00


def kiss_unescape(data: bytes) -> bytes:
    """Undo KISS byte-stuffing: FESC TFEND -> FEND, FESC TFESC -> FESC."""
    return data.replace(bytes([FESC, TFEND]), bytes([FEND])).replace(
        bytes([FESC, TFESC]), bytes([FESC])
    )


class KissDeframer:
    """Incremental KISS decoder. feed() bytes, get complete AX.25 frames back."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        """Consume a chunk of stream; return payloads of any completed data frames."""
        self._buf.extend(chunk)
        frames: list[bytes] = []
        while True:
            try:
                end = self._buf.index(FEND)
            except ValueError:
                break  # no complete frame yet; keep buffering
            raw = bytes(self._buf[:end])
            del self._buf[: end + 1]
            if not raw:
                continue  # back-to-back FENDs (idle line / frame borders)
            if raw[0] & 0x0F != CMD_DATA:
                continue  # SetHardware, TXDELAY, ... — not received data
            payload = kiss_unescape(raw[1:])
            if payload:
                frames.append(payload)
        return frames
