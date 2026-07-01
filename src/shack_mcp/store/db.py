"""Storage core: WAL-mode SQLite shared by collectors and the MCP server.

Discipline (see CLAUDE.md and docs/lessons/01-architecture.md):
- one writer per table family; the MCP server writes only commands/captures
- short transactions; wal_autocheckpoint stays on (a sibling project once
  grew a 2.5 GB WAL by violating this)
- idempotent writes: content-hash PKs + INSERT OR IGNORE
"""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from shack_mcp.models import AprsFrame, Spot

BUSY_TIMEOUT_MS = 60_000
WAL_AUTOCHECKPOINT_PAGES = 1000  # ~4 MB with 4 KiB pages

SCHEMA = """
CREATE TABLE IF NOT EXISTS aprs_frames (
    frame_id     TEXT PRIMARY KEY,
    received_at  TEXT NOT NULL,
    source_call  TEXT NOT NULL,
    dest         TEXT NOT NULL,
    path         TEXT,
    info         TEXT NOT NULL,
    lat          REAL,
    lon          REAL,
    altitude_m   REAL,
    symbol       TEXT,
    comment      TEXT,
    raw_hex      TEXT,
    collector    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_frames_received ON aprs_frames(received_at);
CREATE INDEX IF NOT EXISTS idx_frames_source ON aprs_frames(source_call);

CREATE TABLE IF NOT EXISTS spots (
    spot_id       TEXT PRIMARY KEY,
    mode          TEXT NOT NULL CHECK (mode IN ('ft8', 'wspr')),
    slot_utc      TEXT NOT NULL,
    band          TEXT NOT NULL,
    dial_freq_hz  INTEGER NOT NULL,
    audio_freq_hz INTEGER,
    snr_db        REAL,
    dt_s          REAL,
    message       TEXT NOT NULL,
    de_call       TEXT,
    grid          TEXT,
    collector     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_spots_slot ON spots(slot_utc);
CREATE INDEX IF NOT EXISTS idx_spots_band ON spots(band, slot_utc);

CREATE TABLE IF NOT EXISTS tles (
    norad_id   INTEGER NOT NULL,
    epoch      TEXT NOT NULL,
    name       TEXT NOT NULL,
    line1      TEXT NOT NULL,
    line2      TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    UNIQUE (norad_id, epoch)
);

CREATE TABLE IF NOT EXISTS passes (
    pass_id     TEXT PRIMARY KEY,
    norad_id    INTEGER NOT NULL,
    name        TEXT NOT NULL,
    aos_utc     TEXT NOT NULL,
    tca_utc     TEXT NOT NULL,
    los_utc     TEXT NOT NULL,
    max_el_deg  REAL NOT NULL,
    aos_az_deg  REAL NOT NULL,
    los_az_deg  REAL NOT NULL,
    tle_epoch   TEXT NOT NULL,
    computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS captures (
    capture_id      TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    pass_id         TEXT,
    freq_hz         INTEGER,
    mode            TEXT,
    antenna         TEXT,
    scheduled_start TEXT NOT NULL,
    duration_s      INTEGER NOT NULL,
    priority        INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (status IN
        ('scheduled', 'recording', 'done', 'failed', 'cancelled')),
    wav_path        TEXT,
    error           TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS commands (
    command_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT UNIQUE,
    target          TEXT NOT NULL,
    verb            TEXT NOT NULL,
    params_json     TEXT NOT NULL DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'claimed', 'done', 'failed', 'expired')),
    result_json     TEXT,
    created_at      TEXT NOT NULL,
    claimed_at      TEXT,
    expires_at      TEXT
);

CREATE TABLE IF NOT EXISTS devices (
    device_id   TEXT PRIMARY KEY,
    driver      TEXT NOT NULL,
    serial      TEXT,
    freq_min_hz INTEGER,
    freq_max_hz INTEGER,
    notes       TEXT
);

CREATE TABLE IF NOT EXISTS leases (
    device_id            TEXT PRIMARY KEY REFERENCES devices(device_id),
    owner                TEXT NOT NULL,
    priority             INTEGER NOT NULL,
    acquired_at          TEXT NOT NULL,
    heartbeat_at         TEXT NOT NULL,
    preempt_requested_by TEXT,
    preempt_priority     INTEGER
);

CREATE TABLE IF NOT EXISTS collector_heartbeats (
    collector    TEXT PRIMARY KEY,
    pid          INTEGER NOT NULL,
    started_at   TEXT NOT NULL,
    heartbeat_at TEXT NOT NULL,
    state_json   TEXT NOT NULL DEFAULT '{}'
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a WAL-mode connection with house pragmas applied."""
    conn = sqlite3.connect(path, isolation_level=None)  # autocommit; explicit BEGIN where needed
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute(f"PRAGMA wal_autocheckpoint = {WAL_AUTOCHECKPOINT_PAGES}")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def insert_frame(conn: sqlite3.Connection, frame: AprsFrame) -> bool:
    """Idempotent frame ingest. Returns True if a row was written."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO aprs_frames
           (frame_id, received_at, source_call, dest, path, info,
            lat, lon, altitude_m, symbol, comment, raw_hex, collector)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            frame.frame_id,
            frame.received_at.isoformat(),
            frame.source_call,
            frame.dest,
            frame.path,
            frame.info,
            frame.lat,
            frame.lon,
            frame.altitude_m,
            frame.symbol,
            frame.comment,
            frame.raw_hex,
            frame.collector,
        ),
    )
    return cur.rowcount == 1


def insert_spot(conn: sqlite3.Connection, spot: Spot) -> bool:
    """Idempotent spot ingest. Returns True if a row was written."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO spots
           (spot_id, mode, slot_utc, band, dial_freq_hz, audio_freq_hz,
            snr_db, dt_s, message, de_call, grid, collector)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            spot.spot_id,
            spot.mode,
            spot.slot_utc.isoformat(),
            spot.band,
            spot.dial_freq_hz,
            spot.audio_freq_hz,
            spot.snr_db,
            spot.dt_s,
            spot.message,
            spot.de_call,
            spot.grid,
            spot.collector,
        ),
    )
    return cur.rowcount == 1


def heartbeat(
    conn: sqlite3.Connection, collector: str, pid: int, state: dict | None = None
) -> None:
    """Upsert this collector's liveness row (feeds shack://status)."""
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """INSERT INTO collector_heartbeats (collector, pid, started_at, heartbeat_at, state_json)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(collector) DO UPDATE SET
               pid = excluded.pid,
               heartbeat_at = excluded.heartbeat_at,
               state_json = excluded.state_json""",
        (collector, pid, now, now, json.dumps(state or {})),
    )
