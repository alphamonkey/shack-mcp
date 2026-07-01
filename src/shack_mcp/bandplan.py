"""Static band-plan knowledge: dial frequencies (Hz) and band edges.

Sources: WSJT-X default frequency list, ARRL band plan (ITU Region 2).
The HF monitor's band rotation and the MCP `shack://bandplan` resource both
read from here — one table, no magic numbers elsewhere.
"""

APRS_NA_HZ = 144_390_000

FT8_DIAL_HZ: dict[str, int] = {
    "160m": 1_840_000,
    "80m": 3_573_000,
    "40m": 7_074_000,
    "30m": 10_136_000,
    "20m": 14_074_000,
    "17m": 18_100_000,
    "15m": 21_074_000,
    "12m": 24_915_000,
    "10m": 28_074_000,
    "6m": 50_313_000,
    "2m": 144_174_000,
}

WSPR_DIAL_HZ: dict[str, int] = {
    "160m": 1_836_600,
    "80m": 3_568_600,
    "40m": 7_038_600,
    "30m": 10_138_700,
    "20m": 14_095_600,
    "17m": 18_104_600,
    "15m": 21_094_600,
    "12m": 24_924_600,
    "10m": 28_124_600,
}

SATELLITE_HZ: dict[str, int] = {
    "ISS": 145_825_000,       # packet/APRS digipeater
    "NOAA-15": 137_620_000,   # APT
    "NOAA-19": 137_100_000,   # APT
}

# (low_hz, high_hz) edges, ITU Region 2 amateur allocations (plus 137 MHz
# weather-sat band for band_for_freq completeness).
BAND_EDGES_HZ: dict[str, tuple[int, int]] = {
    "160m": (1_800_000, 2_000_000),
    "80m": (3_500_000, 4_000_000),
    "40m": (7_000_000, 7_300_000),
    "30m": (10_100_000, 10_150_000),
    "20m": (14_000_000, 14_350_000),
    "17m": (18_068_000, 18_168_000),
    "15m": (21_000_000, 21_450_000),
    "12m": (24_890_000, 24_990_000),
    "10m": (28_000_000, 29_700_000),
    "6m": (50_000_000, 54_000_000),
    "2m": (144_000_000, 148_000_000),
    "70cm": (420_000_000, 450_000_000),
    "wxsat": (137_000_000, 138_000_000),
}


def band_for_freq(freq_hz: int) -> str | None:
    """Name the band containing freq_hz, or None if outside every allocation."""
    for band, (low, high) in BAND_EDGES_HZ.items():
        if low <= freq_hz <= high:
            return band
    return None


def ft8_bands() -> list[str]:
    """FT8-capable bands, sorted by frequency ascending."""
    return sorted(FT8_DIAL_HZ, key=FT8_DIAL_HZ.__getitem__)
