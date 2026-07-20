"""CLI entry point: `shack`.

argparse, stdlib-only — a deliberate choice over click for a server meant to
be read by learners: no decorator magic between you and sys.argv.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from shack_mcp import __version__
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


def _cmd_collect_aprs(args: argparse.Namespace) -> int:
    from shack_mcp.collectors.aprs import make_aprs_collector
    from shack_mcp.config import load_config

    cfg = load_config()
    conn = connect(args.db)
    try:
        init_db(conn)
        collector = make_aprs_collector(conn, cfg, kiss=args.kiss)
        n = collector.run()
        print(f"aprs collector stopped after {n} new frames")
    finally:
        conn.close()
    return 0


def _cmd_collect_scheduler(args: argparse.Namespace) -> int:
    from shack_mcp.collectors.scheduler import make_scheduler_collector
    from shack_mcp.config import load_config

    cfg = load_config()
    conn = connect(args.db)
    try:
        init_db(conn)
        n = make_scheduler_collector(conn, cfg).run()
        print(f"scheduler stopped after completing {n} units")
    finally:
        conn.close()
    return 0


def _cmd_collect_hfmonitor(args: argparse.Namespace) -> int:
    from shack_mcp.collectors.hfmonitor import make_hfmonitor_collector
    from shack_mcp.config import load_config

    cfg = load_config()
    conn = connect(args.db)
    try:
        init_db(conn)
        n = make_hfmonitor_collector(conn, cfg).run()
        print(f"hf monitor stopped after {n} new spots")
    finally:
        conn.close()
    return 0


def _cmd_fixtures_import(args: argparse.Namespace) -> int:
    from shack_mcp.config import load_config
    from shack_mcp.fixtures import dump_to_fixture

    data = Path(args.file).read_bytes()
    entries, stats = dump_to_fixture(data, fmt=args.format, spacing=args.spacing)

    if args.out:
        out = Path(args.out)
    else:
        cfg = load_config()
        out = Path(cfg.fixtures_dir) / "aprs" / (Path(args.file).stem + ".jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")

    print(f"{args.file}: {stats.frames} AX.25 frames recovered")
    print(f"  {stats.converted} converted to TNC2 ({stats.frames - stats.converted} non-UI/F0 dropped)")
    print(f"  {stats.aprs} parse as APRS and will replay into the DB")
    print(f"wrote {out}")
    print("note: real captures carry real callsigns — think before committing this file")
    return 0


def _cmd_tles_refresh(args: argparse.Namespace) -> int:
    from shack_mcp.sky.tle_source import (
        REFRESH_MIN_AGE_S,
        fetch_tle_text,
        last_fetch_at,
        parse_tle,
        store_tles,
    )

    conn = connect(args.db)
    try:
        init_db(conn)
        last = last_fetch_at(conn)
        if last is not None and not args.force:
            age = (datetime.now(UTC) - last).total_seconds()
            if age < REFRESH_MIN_AGE_S:
                print(
                    f"last fetch was {age / 3600:.1f}h ago (< {REFRESH_MIN_AGE_S // 3600}h); "
                    "be polite to Celestrak or use --force"
                )
                return 0
        tles = parse_tle(fetch_tle_text(group=args.group))
        new = store_tles(conn, tles)
        print(f"group {args.group!r}: {len(tles)} TLEs fetched, {new} new element sets stored")
    finally:
        conn.close()
    return 0


def _cmd_passes(args: argparse.Namespace) -> int:
    from shack_mcp.config import load_config
    from shack_mcp.sky.passes import predict_passes, store_passes
    from shack_mcp.sky.tle_source import match_satellite
    from shack_mcp.store.queries import latest_tles

    cfg = load_config()
    conn = connect(args.db)
    try:
        init_db(conn)
        tles = latest_tles(conn)
        matches = match_satellite(tles, args.sat)
        if len(matches) != 1:
            names = sorted(t.name for t in matches) or "(none — run: shack tles refresh)"
            print(f"need exactly one satellite, {args.sat!r} matched: {names}", file=sys.stderr)
            return 1
        tle = matches[0]

        passes = predict_passes(
            tle, cfg.lat, cfg.lon, cfg.alt_m,
            start=datetime.now(UTC), hours=args.hours,
            min_elevation_deg=args.min_el,
        )
        store_passes(conn, passes)
        age_d = (datetime.now(UTC) - tle.epoch).total_seconds() / 86400
        print(f"{tle.name} (NORAD {tle.norad_id}), TLE age {age_d:.1f}d, "
              f"next {args.hours:.0f}h above {args.min_el:.0f}°: {len(passes)} passes")
        for p in passes:
            dur = int((p.los_utc - p.aos_utc).total_seconds())
            print(f"  {p.aos_utc:%m-%d %H:%MZ}  max el {p.max_el_deg:4.1f}°  "
                  f"{dur // 60}m{dur % 60:02d}s  az {p.aos_az_deg:.0f}°→{p.los_az_deg:.0f}°")
    finally:
        conn.close()
    return 0


def _cmd_version(_args: argparse.Namespace) -> int:
    print(__version__)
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

    aprs = collect_sub.add_parser("aprs", help="live APRS via rtl_fm|direwolf")
    aprs.add_argument("--db", default="shack.db")
    aprs.add_argument(
        "--kiss",
        metavar="HOST:PORT",
        help="attach to an existing KISS TNC instead of spawning rtl_fm|direwolf",
    )
    aprs.set_defaults(func=_cmd_collect_aprs)

    sched = collect_sub.add_parser("scheduler", help="capture scheduler + command runner")
    sched.add_argument("--db", default="shack.db")
    sched.set_defaults(func=_cmd_collect_scheduler)

    hfmon = collect_sub.add_parser("hfmonitor", help="FT8 band rotation (needs wsjtx)")
    hfmon.add_argument("--db", default="shack.db")
    hfmon.set_defaults(func=_cmd_collect_hfmonitor)

    fixtures = sub.add_parser("fixtures", help="fixture management")
    fx_sub = fixtures.add_subparsers(dest="fixtures_command", required=True)
    fx_imp = fx_sub.add_parser("import", help="convert a raw packet dump to JSONL")
    fx_imp.add_argument("file", help="raw dump to convert")
    fx_imp.add_argument(
        "--format", choices=("ax25fcs", "kiss"), default="ax25fcs",
        help="ax25fcs: bare frames + FCS, back to back; kiss: FEND-delimited",
    )
    fx_imp.add_argument("--out", help="output path (default: <fixtures_dir>/aprs/<stem>.jsonl)")
    fx_imp.add_argument("--spacing", type=float, default=10.0,
                        help="seconds between frames in the synthesized timeline")
    fx_imp.set_defaults(func=_cmd_fixtures_import)

    tles = sub.add_parser("tles", help="TLE (orbital element) management")
    tles_sub = tles.add_subparsers(dest="tles_command", required=True)
    refresh = tles_sub.add_parser("refresh", help="fetch fresh elements from Celestrak")
    refresh.add_argument("--db", default="shack.db")
    refresh.add_argument("--group", default="amateur", help="Celestrak group name")
    refresh.add_argument("--force", action="store_true",
                         help="skip the be-polite-to-Celestrak age check")
    refresh.set_defaults(func=_cmd_tles_refresh)

    passes = sub.add_parser("passes", help="predict satellite passes over the QTH")
    passes.add_argument("--db", default="shack.db")
    passes.add_argument("--sat", default="ISS", help="NORAD id or name fragment")
    passes.add_argument("--hours", type=float, default=24.0)
    passes.add_argument("--min-el", type=float, default=10.0,
                        help="ignore passes peaking below this elevation")
    passes.set_defaults(func=_cmd_passes)

    version = sub.add_parser("version", help="print the package version")
    version.set_defaults(func=_cmd_version)

    mcp_cmd = sub.add_parser("mcp", help="serve MCP over stdio (for clients)")
    mcp_cmd.set_defaults(func=_cmd_mcp)

    demo = sub.add_parser("demo", help="zero-hardware demo: replay + hookup help")
    demo.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    demo.set_defaults(func=_cmd_demo)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(cli())
