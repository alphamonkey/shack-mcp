"""Challenge 03 — KISS unescaping + AX.25 address decode (Lesson 03).

Implement both functions, then run:

    pytest -m challenge -k c03

Reference implementations exist in src/shack_mcp/decode/ — no peeking until
green. Bonus: your own old packet dumps are ground truth; `shack fixtures
import` runs the real versions of exactly these two algorithms.
"""


def kiss_unescape(data: bytes) -> bytes:
    """Undo KISS byte-stuffing.

    Requirements:
    - FESC (0xDB) followed by TFEND (0xDC) becomes FEND (0xC0)
    - FESC followed by TFESC (0xDD) becomes FESC
    - every other byte passes through untouched
    - the two rules must not cascade: bytes produced by one substitution
      are output, not re-examined (a state machine or a careful replace
      order both work — prove yours with the tests)
    """
    raise NotImplementedError


def decode_address(addr: bytes) -> tuple[str, int, bool]:
    """Decode one 7-octet AX.25 address field.

    Requirements:
    - input is exactly 7 bytes: 6 callsign octets + 1 SSID octet
    - each callsign character is transmitted shifted LEFT one bit;
      undo that, then strip the space padding on the right
    - SSID is bits 1-4 of the last octet (i.e. (octet >> 1) & 0x0F)
    - also return the top bit (0x80) of the SSID octet as a bool — it's
      the H "has-been-digipeated" bit on digipeater addresses
    - return (callsign, ssid, top_bit)
    """
    raise NotImplementedError
