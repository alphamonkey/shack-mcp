"""Models: dataclasses and stable content-hash IDs.

The ID functions are the idempotency backbone: a digipeated APRS frame heard
twice within one 30-second bucket must hash to the same frame_id so the
second INSERT is ignored.
"""

from datetime import UTC, datetime

from shack_mcp.models import AprsFrame, Spot, frame_id, spot_id

T0 = datetime(2026, 7, 1, 12, 0, 5, tzinfo=UTC)


class TestFrameId:
    def test_same_frame_same_bucket_same_id(self):
        a = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0)
        b = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0.replace(second=20))
        assert a == b  # 12:00:05 and 12:00:20 share the 30 s bucket

    def test_next_bucket_differs(self):
        a = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0)
        b = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0.replace(second=35))
        assert a != b

    def test_different_source_differs(self):
        a = frame_id("K6XYZ-9", "payload", T0)
        b = frame_id("W1AW-1", "payload", T0)
        assert a != b

    def test_is_hex_digest(self):
        fid = frame_id("K6XYZ-9", "payload", T0)
        assert len(fid) == 64
        int(fid, 16)  # raises if not hex


class TestSpotId:
    def test_stable(self):
        slot = datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)
        a = spot_id("ft8", slot, 14_074_000, "CQ JA1ABC PM95")
        b = spot_id("ft8", slot, 14_074_000, "CQ JA1ABC PM95")
        assert a == b

    def test_mode_distinguishes(self):
        slot = datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)
        assert spot_id("ft8", slot, 14_074_000, "X") != spot_id(
            "wspr", slot, 14_074_000, "X"
        )


class TestDataclasses:
    def test_aprs_frame_round_trip(self):
        f = AprsFrame(
            frame_id=frame_id("K6XYZ-9", "payload", T0),
            received_at=T0,
            source_call="K6XYZ-9",
            dest="APRS",
            path="WIDE1-1,WIDE2-1",
            info="payload",
            lat=37.75,
            lon=-122.45,
            altitude_m=None,
            symbol="/>",
            comment="hello",
            raw_hex=None,
            collector="replay",
        )
        assert f.source_call == "K6XYZ-9"
        assert f.lat == 37.75

    def test_spot_optional_fields_default(self):
        s = Spot(
            spot_id="x",
            mode="ft8",
            slot_utc=T0,
            band="20m",
            dial_freq_hz=14_074_000,
            audio_freq_hz=1210,
            snr_db=-12,
            dt_s=0.2,
            message="CQ JA1ABC PM95",
            collector="replay",
        )
        assert s.de_call is None
        assert s.grid is None
