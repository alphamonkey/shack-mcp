"""Challenge 04 — AOS/LOS crossing finder + Doppler from ranges (Lesson 04).

Implement both functions, then run:

    pytest -m challenge -k c04

Reference implementations exist in src/shack_mcp/sky/ — no peeking until
green. Both are the "no skyfield allowed" versions of what the real code
does: pass-finding is just root-finding on an elevation curve, and Doppler
is just the derivative of range.
"""


def elevation_crossings(
    samples: list[tuple[float, float]], threshold: float
) -> list[tuple[float, float]]:
    """AOS/LOS times from a coarse (t_seconds, elevation_deg) timeline.

    Requirements:
    - samples are (time_s, elevation_deg), sorted by time
    - a pass starts where elevation rises through `threshold` and ends
      where it falls back through; return one (aos_s, los_s) per pass
    - crossing times are found by LINEAR INTERPOLATION between the two
      samples that bracket the threshold — not by returning a sample time
    - a sample exactly at threshold counts as above it
    - incomplete passes (already up at the first sample, or still up at
      the last) are dropped
    """
    raise NotImplementedError


def doppler_from_ranges(
    t0_s: float, range0_km: float, t1_s: float, range1_km: float, freq_hz: float
) -> float:
    """Average Doppler shift (Hz) over an interval, from two range samples.

    Requirements:
    - range rate is the finite difference d(range)/dt, in m/s
    - shift = -(range_rate / c) * freq_hz, with c = 299_792_458.0 m/s
    - positive result while the satellite approaches (range shrinking)
    """
    raise NotImplementedError
