"""Import raw packet dumps as replay fixtures.

Real captures are the best fixtures — but they arrive in whatever framing
the tool that made them used. Supported dialects:

- `kiss`:    FEND-delimited KISS stream (a logged TNC connection)
- `ax25fcs`: bare AX.25 frames back-to-back, each trailed by its 2-byte FCS
             (self-delimiting only via CRC scan — see decode/ax25.py)

Raw dumps carry no timestamps, so the timeline is synthesized: frames are
spaced `spacing` seconds apart. Good enough for replay demos; honest about
what was never recorded.

Privacy note: real dumps contain real callsigns. Committing an imported
fixture publishes them — the CLI prints a reminder, the decision is yours.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from shack_mcp.decode.aprs import parse_tnc2
from shack_mcp.decode.ax25 import ax25_to_tnc2, split_fcs_stream
from shack_mcp.decode.kiss import KissDeframer

FORMATS = ("ax25fcs", "kiss")


@dataclass(frozen=True, slots=True)
class ImportStats:
    frames: int  # AX.25 frames recovered from the dump
    converted: int  # of those, UI/PID-F0 -> TNC2 text
    aprs: int  # of those, parseable as APRS


def dump_to_fixture(
    data: bytes, fmt: str, spacing: float = 10.0
) -> tuple[list[dict], ImportStats]:
    """Convert a raw dump to fixture entries + an honest accounting."""
    if fmt == "ax25fcs":
        frames = split_fcs_stream(data)
    elif fmt == "kiss":
        frames = KissDeframer().feed(data)
    else:
        raise ValueError(f"format must be one of {FORMATS}, got {fmt!r}")

    now = datetime.now(UTC)
    entries: list[dict] = []
    aprs = 0
    for frame in frames:
        tnc2 = ax25_to_tnc2(frame)
        if tnc2 is None:
            continue
        if parse_tnc2(tnc2, received_at=now, collector="import") is not None:
            aprs += 1
        entries.append({"t_offset_s": len(entries) * spacing, "tnc2": tnc2})
    return entries, ImportStats(frames=len(frames), converted=len(entries), aprs=aprs)
