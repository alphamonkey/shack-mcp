"""Command queue + capture bookkeeping: the MCP server's only write surface.

Idempotency keys make retried tool calls safe (a retry returns the same
command/capture, never a duplicate); claims run under BEGIN IMMEDIATE so
two scheduler ticks can't both grab one command.
"""

from datetime import UTC, datetime, timedelta

import pytest

from shack_mcp.commands.captures import (
    cancel_capture,
    create_capture,
    due_captures,
    find_conflicts,
    list_captures,
    mark_capture,
    overlaps,
)
from shack_mcp.commands.queue import claim_next, enqueue, expire_stale, finish
from shack_mcp.store.db import connect, init_db

T0 = datetime(2026, 7, 6, 12, 0, tzinfo=UTC)


def _at(minutes: float):
    return T0 + timedelta(minutes=minutes)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "cmd.db")
    init_db(c)
    yield c
    c.close()


class TestQueue:
    def test_enqueue_and_claim(self, conn):
        cid = enqueue(conn, target="scheduler", verb="refresh_tles", now_fn=lambda: T0)
        cmd = claim_next(conn, target="scheduler", now_fn=lambda: T0)
        assert cmd["command_id"] == cid
        assert cmd["verb"] == "refresh_tles"
        assert claim_next(conn, target="scheduler", now_fn=lambda: T0) is None

    def test_idempotency_key_returns_same_command(self, conn):
        a = enqueue(conn, "scheduler", "refresh_tles", idempotency_key="k1", now_fn=lambda: T0)
        b = enqueue(conn, "scheduler", "refresh_tles", idempotency_key="k1", now_fn=lambda: T0)
        assert a == b
        assert conn.execute("SELECT COUNT(*) FROM commands").fetchone()[0] == 1

    def test_claim_is_fifo_and_target_scoped(self, conn):
        first = enqueue(conn, "scheduler", "refresh_tles", now_fn=lambda: T0)
        enqueue(conn, "hfmonitor", "park_band", now_fn=lambda: T0)
        second = enqueue(conn, "scheduler", "refresh_tles", params={"group": "weather"}, now_fn=lambda: _at(1))
        assert claim_next(conn, "scheduler", now_fn=lambda: _at(2))["command_id"] == first
        assert claim_next(conn, "scheduler", now_fn=lambda: _at(2))["command_id"] == second

    def test_expired_commands_are_never_claimed(self, conn):
        enqueue(conn, "scheduler", "refresh_tles", ttl_s=60, now_fn=lambda: T0)
        assert claim_next(conn, "scheduler", now_fn=lambda: _at(2)) is None
        assert expire_stale(conn, now_fn=lambda: _at(2)) == 1
        status = conn.execute("SELECT status FROM commands").fetchone()[0]
        assert status == "expired"

    def test_finish_records_result(self, conn):
        cid = enqueue(conn, "scheduler", "refresh_tles", now_fn=lambda: T0)
        claim_next(conn, "scheduler", now_fn=lambda: T0)
        finish(conn, cid, status="done", result={"new": 93})
        row = conn.execute("SELECT status, result_json FROM commands").fetchone()
        assert row[0] == "done" and "93" in row[1]


class TestOverlap:
    """Reference for challenge c05: interval logic everyone gets wrong once."""

    def test_disjoint(self):
        assert not overlaps(_at(0), 60, _at(2), 60)

    def test_contained(self):
        assert overlaps(_at(0), 600, _at(1), 60)

    def test_partial(self):
        assert overlaps(_at(0), 90, _at(1), 90)

    def test_touching_endpoints_do_not_overlap(self):
        # [12:00, 12:01) then [12:01, 12:02) — back-to-back is legal.
        assert not overlaps(_at(0), 60, _at(1), 60)


class TestCaptures:
    def test_create_and_list(self, conn):
        cap = create_capture(
            conn, freq_hz=145_825_000, start=_at(10), duration_s=600,
            priority=90, mode="wav", now_fn=lambda: T0,
        )
        assert cap["status"] == "scheduled"
        assert list_captures(conn)[0]["capture_id"] == cap["capture_id"]

    def test_idempotency_key_no_double_schedule(self, conn):
        kw = dict(freq_hz=145_825_000, start=_at(10), duration_s=600,
                  priority=90, mode="wav", idempotency_key="pass-42", now_fn=lambda: T0)
        a = create_capture(conn, **kw)
        b = create_capture(conn, **kw)
        assert a["capture_id"] == b["capture_id"]
        assert conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 1

    def test_conflict_detection(self, conn):
        create_capture(conn, freq_hz=145_825_000, start=_at(10), duration_s=600,
                       priority=90, mode="wav", now_fn=lambda: T0)
        clash = find_conflicts(conn, start=_at(15), duration_s=600)
        assert len(clash) == 1
        assert find_conflicts(conn, start=_at(20), duration_s=60) == []

    def test_cancel_only_scheduled(self, conn):
        cap = create_capture(conn, freq_hz=145_825_000, start=_at(10), duration_s=60,
                             priority=90, mode="wav", now_fn=lambda: T0)
        assert cancel_capture(conn, cap["capture_id"], now_fn=lambda: T0) is True
        assert cancel_capture(conn, cap["capture_id"], now_fn=lambda: T0) is False

    def test_due_captures(self, conn):
        cap = create_capture(conn, freq_hz=145_825_000, start=_at(10), duration_s=60,
                             priority=90, mode="wav", now_fn=lambda: T0)
        assert due_captures(conn, now_fn=lambda: _at(9), lead_s=30) == []
        due = due_captures(conn, now_fn=lambda: _at(9.8), lead_s=30)
        assert [d["capture_id"] for d in due] == [cap["capture_id"]]

    def test_mark_capture_transitions(self, conn):
        cap = create_capture(conn, freq_hz=145_825_000, start=_at(10), duration_s=60,
                             priority=90, mode="wav", now_fn=lambda: T0)
        mark_capture(conn, cap["capture_id"], "recording", now_fn=lambda: _at(10))
        mark_capture(conn, cap["capture_id"], "done", wav_path="/tmp/x.wav", now_fn=lambda: _at(11))
        row = conn.execute("SELECT status, wav_path FROM captures").fetchone()
        assert row == ("done", "/tmp/x.wav")
