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
DEFAULT_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "aprs" / "bay_hour.jsonl"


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


def _cmd_collect_replay(args: argparse.Namespace) -> int:
    from shack_mcp.collectors.replay import ReplayCollector

    conn = connect(args.db)
    try:
        init_db(conn)
        n = ReplayCollector(
            conn, fixture=Path(args.fixture), speed=args.speed
        ).run()
        print(f"replayed {n} frames from {args.fixture}")
    finally:
        conn.close()
    return 0


def _cmd_mcp(_args: argparse.Namespace) -> int:
    from shack_mcp.server.app import run

    run()  # blocks, serving stdio
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    """One-liner: init + instant replay + print client hookup instructions."""
    from shack_mcp.config import load_config

    cfg = load_config()
    conn = connect(cfg.db_path)
    try:
        init_db(conn)
        from shack_mcp.collectors.replay import ReplayCollector

        n = ReplayCollector(conn, fixture=Path(args.fixture), speed=0.0).run()
    finally:
        conn.close()

    shack_bin = Path(sys.argv[0]).resolve()
    print(f"demo ready: {n} APRS frames replayed into {cfg.db_path}\n")
    print("Attach a client, then ask: \"who's been heard on 2m in the last hour?\"\n")
    print("Claude Code:")
    print(f"  claude mcp add shack -- {shack_bin} mcp\n")
    print("Claude Desktop (claude_desktop_config.json):")
    print(
        f'  {{"mcpServers": {{"shack": {{"command": "{shack_bin}", "args": ["mcp"]}}}}}}'
    )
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

    collect = sub.add_parser("collect", help="run a collector in the foreground")
    collect_sub = collect.add_subparsers(dest="collector", required=True)
    replay = collect_sub.add_parser("replay", help="stream a fixture into the DB")
    replay.add_argument("--db", default="shack.db")
    replay.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    replay.add_argument("--speed", type=float, default=60.0,
                        help="1=realtime, 60=minute/sec, 0=instant")
    replay.set_defaults(func=_cmd_collect_replay)

    mcp_cmd = sub.add_parser("mcp", help="serve MCP over stdio (for clients)")
    mcp_cmd.set_defaults(func=_cmd_mcp)

    demo = sub.add_parser("demo", help="zero-hardware demo: replay + hookup help")
    demo.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    demo.set_defaults(func=_cmd_demo)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(cli())
