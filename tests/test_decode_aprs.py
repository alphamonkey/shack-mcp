"""TNC2 parsing: one seam for both replay fixtures and (later) live KISS frames."""

from datetime import UTC, datetime

from shack_mcp.decode.aprs import parse_tnc2

T0 = datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)


def test_position_frame():
    f = parse_tnc2(
        "K6XYZ-9>APDR16,WIDE1-1,WIDE2-1:!3744.80N/12224.90W>082/035/A=000210 mobile north on 101",
        received_at=T0,
        collector="test",
    )
    assert f is not None
    assert f.source_call == "K6XYZ-9"
    assert f.dest == "APDR16"
    assert f.path == "WIDE1-1,WIDE2-1"
    assert abs(f.lat - 37.7467) < 0.001
    assert abs(f.lon - (-122.415)) < 0.001
    assert f.altitude_m is not None and 50 < f.altitude_m < 80  # 210 ft ≈ 64 m
    assert "mobile north" in (f.comment or "")


def test_status_frame_has_no_position():
    f = parse_tnc2(
        "KE6ABC>APRS,WIDE1-1:>Testing new j-pole, 73",
        received_at=T0,
        collector="test",
    )
    assert f is not None
    assert f.source_call == "KE6ABC"
    assert f.lat is None and f.lon is None


def test_weather_frame_parses_with_position():
    f = parse_tnc2(
        "N6WX-1>APRS,WIDE2-1:!3745.10N/12226.30W_090/003g008t062r000p000h78b10142 Twin Peaks WX",
        received_at=T0,
        collector="test",
    )
    assert f is not None
    assert f.lat is not None


def test_garbage_returns_none():
    assert parse_tnc2("not an aprs frame at all", received_at=T0, collector="t") is None


def test_frame_id_is_stable_content_hash():
    line = "K6XYZ-9>APDR16,WIDE1-1:!3744.80N/12224.90W>hello"
    a = parse_tnc2(line, received_at=T0, collector="t")
    b = parse_tnc2(
        # same frame heard via a digipeater 10 s later: path differs, id must not
        "K6XYZ-9>APDR16,W6PW-3*,WIDE2-1:!3744.80N/12224.90W>hello",
        received_at=T0.replace(second=10),
        collector="t",
    )
    assert a.frame_id == b.frame_id
