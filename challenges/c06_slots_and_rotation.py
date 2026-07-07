"""Challenge 06 — slot boundaries + band rotation (Lesson 06).

Implement both functions, then run:

    pytest -m challenge -k c06

Reference implementations exist in src/shack_mcp/ — no peeking until green.
Time-slotted modes live or die on these edge cases: an off-by-one slot
boundary records fourteen seconds of one transmission and one of the next,
and decodes neither.
"""

from datetime import datetime


def next_slot_start(t: datetime, slot_s: int) -> datetime:
    """First slot boundary at or after t.

    Requirements:
    - slots are aligned to the Unix epoch (so 15 s slots land on UTC
      :00/:15/:30/:45, 120 s slots on even minutes)
    - t exactly on a boundary returns t itself
    - even one microsecond past a boundary means the NEXT boundary
    - return an aware UTC datetime
    """
    raise NotImplementedError


def rotation_band(
    bands: list[str], slot_index: int, dwell_slots: int, parked: str | None = None
) -> str:
    """Which band the HF monitor listens on for a given slot.

    Requirements:
    - dwell dwell_slots consecutive slots per band, walking `bands` in
      order and wrapping around forever
    - parked (not None) overrides rotation entirely — return it
    - empty `bands` raises ValueError
    """
    raise NotImplementedError
