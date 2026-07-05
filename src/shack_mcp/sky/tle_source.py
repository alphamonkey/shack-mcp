"""TLE acquisition: Celestrak fetch, parse, idempotent store.

A TLE is not a position — it's a curve fit whose accuracy decays away from
its epoch (roughly km-scale error growth per day for LEO). So the storage
key is (norad_id, epoch): every fresh fit is a new row, history is kept,
and consumers ask for "newest fit per satellite".

Celestrak etiquette: the GP endpoint serves no ETag/Last-Modified (verified
2026-07-05), so polite caching is time-based — the CLI refuses to re-fetch
a group more often than REFRESH_MIN_AGE_S unless forced. Elements only
change meaningfully a few times a day; daily refresh is plenty.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

CELESTRAK_GP = "https://celestrak.org/NORAD/elements/gp.php"
REFRESH_MIN_AGE_S = 6 * 3600


@dataclass(frozen=True, slots=True)
class Tle:
    norad_id: int
    name: str
    epoch: datetime
    line1: str
    line2: str


def tle_epoch(line1: str) -> datetime:
    """Decode the epoch field (cols 19-32): 2-digit year + fractional day-of-year.

    Two-digit years use the Sputnik-era window: 57-99 -> 19xx, else 20xx.
    """
    yy = int(line1[18:20])
    year = 1900 + yy if yy >= 57 else 2000 + yy
    day_of_year = float(line1[20:32])
    return datetime(year, 1, 1, tzinfo=UTC) + timedelta(days=day_of_year - 1)


def parse_tle(text: str) -> list[Tle]:
    """Parse Celestrak 3-line format (name / line 1 / line 2)."""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    if len(lines) % 3:
        raise ValueError(f"TLE text is not 3-line sets: {len(lines)} lines")
    tles = []
    for name, l1, l2 in zip(lines[::3], lines[1::3], lines[2::3]):
        if not (l1.startswith("1 ") and l2.startswith("2 ")):
            raise ValueError(f"malformed TLE lines under {name!r}")
        tles.append(
            Tle(
                norad_id=int(l1[2:7]),
                name=name.strip(),
                epoch=tle_epoch(l1),
                line1=l1,
                line2=l2,
            )
        )
    return tles


def fetch_tle_text(group: str = "amateur", client: httpx.Client | None = None) -> str:
    """One GET against Celestrak for a named group. Injectable client for tests."""
    params = {"GROUP": group, "FORMAT": "tle"}
    if client is not None:
        return client.get(CELESTRAK_GP, params=params).raise_for_status().text
    with httpx.Client(timeout=30) as c:
        return c.get(CELESTRAK_GP, params=params).raise_for_status().text


def match_satellite(tles: dict[int, Tle], needle: str) -> list[Tle]:
    """Resolve a NORAD id or name fragment to candidate TLEs.

    Matching is tiered so common shorthand stays unambiguous: exact NORAD id,
    then exact name, then word-prefix ("iss" hits "ISS (ZARYA)" but not
    "SWISSCUBE" — a real collision), then plain substring as a last resort.
    """
    if needle.isdigit() and int(needle) in tles:
        return [tles[int(needle)]]
    n = needle.lower()
    exact = [t for t in tles.values() if t.name.lower() == n]
    if exact:
        return exact
    word_prefix = [
        t for t in tles.values()
        if any(w.startswith(n) for w in t.name.lower().replace("(", " ").split())
    ]
    if word_prefix:
        return word_prefix
    return [t for t in tles.values() if n in t.name.lower()]


def last_fetch_at(conn) -> datetime | None:
    """When we last pulled from Celestrak (politeness throttle input)."""
    row = conn.execute("SELECT MAX(fetched_at) FROM tles").fetchone()
    return datetime.fromisoformat(row[0]) if row and row[0] else None


def store_tles(conn, tles: list[Tle], fetched_at: datetime | None = None) -> int:
    """Idempotent insert; returns how many rows were actually new."""
    fetched = (fetched_at or datetime.now(UTC)).isoformat()
    new = 0
    for t in tles:
        cur = conn.execute(
            """INSERT OR IGNORE INTO tles (norad_id, epoch, name, line1, line2, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (t.norad_id, t.epoch.isoformat(), t.name, t.line1, t.line2, fetched),
        )
        new += cur.rowcount
    return new
