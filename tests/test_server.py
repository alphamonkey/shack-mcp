"""MCP server wiring: tools/resources registered, callable, and JSON-shaped."""

import asyncio
import json
from pathlib import Path

import pytest

from shack_mcp.collectors.replay import ReplayCollector
from shack_mcp.store.db import connect, init_db

FIXTURE = Path(__file__).parent.parent / "fixtures" / "aprs" / "bay_hour.jsonl"


@pytest.fixture()
def shack_db(tmp_path, monkeypatch):
    db = tmp_path / "server.db"
    conn = connect(db)
    init_db(conn)
    ReplayCollector(conn, fixture=FIXTURE, speed=0.0).work()
    conn.close()
    monkeypatch.setenv("SHACK_DB_PATH", str(db))
    return db


def test_tools_and_resources_registered():
    from shack_mcp.server.app import mcp

    tools = {t.name for t in asyncio.run(mcp.list_tools())}
    assert {"search_aprs", "get_aprs_stations"} <= tools

    resources = {str(r.uri) for r in asyncio.run(mcp.list_resources())}
    assert "shack://status" in resources


def test_search_aprs_tool(shack_db):
    from shack_mcp.server.app import search_aprs

    rows = search_aprs(since_hours=2.0, callsign="K6XYZ")
    assert len(rows) == 5
    assert rows[0]["source_call"] == "K6XYZ-9"


def test_get_aprs_stations_tool(shack_db):
    from shack_mcp.server.app import get_aprs_stations

    stations = get_aprs_stations(since_hours=2.0)
    assert len(stations) == 7  # distinct stations in the fixture


def test_status_resource_is_json(shack_db):
    from shack_mcp.server.app import status_resource

    doc = json.loads(status_resource())
    assert doc["rows"]["aprs_frames"] == 18
    assert doc["collectors"][0]["collector"] == "replay"


def test_get_shack_status_tool_mirrors_resource(shack_db):
    # Field lesson: a model asked "is the shack up?" reached for lsusb before
    # an MCP *resource*. Status is deliberately exposed as a tool too.
    from shack_mcp.server.app import get_shack_status, status_resource

    assert get_shack_status() == json.loads(status_resource())


def test_unknown_tool_args_are_rejected(shack_db):
    # Field lesson #2: `hours=10` (wrong name) was silently dropped and the
    # 1-hour default answered instead. Unknown args must fail loudly. This
    # test is the canary for the SDK-internals hardening in app.py — if an
    # mcp upgrade changes ArgModelBase behavior, this is what breaks.
    from shack_mcp.server.app import mcp

    with pytest.raises(Exception, match="hours"):
        asyncio.run(mcp.call_tool("search_aprs", {"hours": 10}))


def test_correct_tool_args_still_work_through_validation(shack_db):
    from shack_mcp.server.app import mcp

    _content, structured = asyncio.run(mcp.call_tool("search_aprs", {"since_hours": 2.0}))
    assert len(structured["result"]) == 18
