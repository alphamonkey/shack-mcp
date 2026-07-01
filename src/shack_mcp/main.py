"""CLI entry point: `shack`.

argparse, stdlib-only — a deliberate choice over click for a server meant to
be read by learners: no decorator magic between you and sys.argv.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from shack_mcp.store.db import connect, init_db

DATA_TABLES = ("aprs_frames", "spots", "tles", "passes", "captures", "commands")


def _cmd_db_init(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        init_db(conn)
    finally:
        conn.close()
    print(f"initialized {args.db}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    if not Path(args.db).exists():
        print(f"no database at {args.db} — run: shack db init", file=sys.stderr)
        return 1
    conn = connect(args.db)
    try:
        print(f"shack status — {args.db}")
        print("\nrows:")
        for table in DATA_TABLES:
            n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"  {table:<14} {n}")
        print("\ncollectors:")
        rows = conn.execute(
            "SELECT collector, pid, heartbeat_at, state_json FROM collector_heartbeats"
        ).fetchall()
        if not rows:
            print("  (none have ever run)")
        now = datetime.now(UTC)
        for collector, pid, hb, state in rows:
            age = (now - datetime.fromisoformat(hb)).total_seconds()
            liveness = "alive" if age < 60 else f"stale ({age:.0f}s)"
            print(f"  {collector:<12} pid={pid} {liveness} {state}")
    finally:
        conn.close()
    return 0


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shack", description=__doc__)
    parser.add_argument("--db", default="shack.db", help="path to shack.db")
    sub = parser.add_subparsers(dest="command", required=True)

    db = sub.add_parser("db", help="database maintenance")
    db_sub = db.add_subparsers(dest="db_command", required=True)
    db_init = db_sub.add_parser("init", help="create schema (idempotent)")
    db_init.add_argument("--db", default="shack.db")
    db_init.set_defaults(func=_cmd_db_init)

    status = sub.add_parser("status", help="show shack health")
    status.add_argument("--db", default="shack.db")
    status.set_defaults(func=_cmd_status)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(cli())
