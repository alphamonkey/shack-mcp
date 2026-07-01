"""Band plan: the static frequency knowledge the HF monitor and APRS chain rely on.

Frequencies are dial frequencies in Hz (integer). Sources: WSJT-X defaults,
ARRL band plan, region 2.
"""

from shack_mcp.bandplan import (
    APRS_NA_HZ,
    FT8_DIAL_HZ,
    SATELLITE_HZ,
    WSPR_DIAL_HZ,
    band_for_freq,
    ft8_bands,
)


class TestKnownFrequencies:
    def test_aprs_north_america(self):
        assert APRS_NA_HZ == 144_390_000

    def test_ft8_20m(self):
        assert FT8_DIAL_HZ["20m"] == 14_074_000

    def test_ft8_40m(self):
        assert FT8_DIAL_HZ["40m"] == 7_074_000

    def test_ft8_covers_major_hf_bands(self):
        # Band-aware means knowing FT8 lives on most HF bands, not just 20m.
        for band in ("80m", "40m", "30m", "20m", "17m", "15m", "12m", "10m"):
            assert band in FT8_DIAL_HZ, f"missing FT8 allocation for {band}"

    def test_wspr_20m(self):
        assert WSPR_DIAL_HZ["20m"] == 14_095_600

    def test_iss_packet(self):
        assert SATELLITE_HZ["ISS"] == 145_825_000


class TestBandForFreq:
    def test_ft8_20m_dial_is_in_20m(self):
        assert band_for_freq(14_074_000) == "20m"

    def test_2m(self):
        assert band_for_freq(144_390_000) == "2m"

    def test_outside_any_band(self):
        assert band_for_freq(123_000_000) is None


def test_ft8_bands_sorted_by_frequency():
    bands = ft8_bands()
    freqs = [FT8_DIAL_HZ[b] for b in bands]
    assert freqs == sorted(freqs)
