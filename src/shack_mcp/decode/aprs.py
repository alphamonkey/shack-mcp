"""APRS frame parsing (TNC2 monitor format) — one seam for replay and live.

Replay fixtures store TNC2 lines; the live chain (M3) will deframe KISS into
the same format and call the same function. `frame_id` hashes source|info|bucket
— deliberately NOT the digipeat path, so the same packet heard direct and via
a digipeater dedupes to one row.
"""

from datetime import datetime

import aprslib
from aprslib.exceptions import ParseError, UnknownFormat

from shack_mcp.models import AprsFrame, frame_id


def parse_tnc2(line: str, received_at: datetime, collector: str) -> AprsFrame | None:
    """Parse a TNC2-format frame. Returns None for undecodable lines."""
    try:
        parsed = aprslib.parse(line)
    except (ParseError, UnknownFormat):
        return None

    info = line.split(":", 1)[1] if ":" in line else ""
    symbol = None
    if parsed.get("symbol"):
        symbol = f"{parsed.get('symbol_table', '/')}{parsed['symbol']}"

    return AprsFrame(
        frame_id=frame_id(parsed["from"], info, received_at),
        received_at=received_at,
        source_call=parsed["from"],
        dest=parsed.get("to", ""),
        path=",".join(parsed.get("path", [])),
        info=info,
        lat=parsed.get("latitude"),
        lon=parsed.get("longitude"),
        altitude_m=parsed.get("altitude"),
        symbol=symbol,
        comment=parsed.get("comment") or parsed.get("status"),
        raw_hex=None,
        collector=collector,
    )
