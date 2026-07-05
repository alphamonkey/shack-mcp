# Lesson 04 — Orbits for programmers: TLEs, passes, and Doppler

*Milestone: M4 · Challenge: `challenges/c04_orbits.py` · Run: `pytest -m challenge -k c04`*

## A TLE is not a position

Two-line element sets are a *model fit*: NORAD tracks an object, fits SGP4's
analytic drag-and-gravity model to the observations, and publishes the
coefficients. Feed those coefficients back into SGP4 (skyfield wraps it) and
you get positions — accurate near the fit's **epoch**, drifting km-per-day
away from it. Three consequences fall out:

- **Storage key is `(norad_id, epoch)`**, not `norad_id`. A fresh fit is a
  new row; "give me the newest fit per bird" (`latest_tles`) is the query
  everything else builds on.
- **Staleness is a first-class output.** Every `predict_passes` response
  carries `tle_age_days`, and the tool docstring tells the model to *look at
  it* when predictions seem off. An answer without its error bars invites
  overconfidence — same reason `shack://status` reports heartbeat age.
- **Refresh is boring and scheduled** — `shack tles refresh` behind a daily
  systemd timer. The plan said "ETag caching" for politeness; reality
  (checked, 2026-07-05) is that Celestrak's GP endpoint sends no cache
  validators at all, so politeness became a time throttle: refuse to
  re-fetch under 6 h old unless `--force`. When the API you planned against
  doesn't exist, adapt the mechanism, keep the principle.

## Where did `refresh_tles`-the-MCP-tool go?

The design sketch listed it. It's deferred to M5, deliberately: the server's
law is *reads tables, writes only commands/captures* — a tool that fetches
from the internet and writes `tles` would make the stateless server a
network client and a third writer. The honest shape is a command the M5
scheduler executes; until that loop exists, a tool that either violated the
law or enqueued into the void would be worse than a CLI. APIs you ship are
promises; don't promise what nothing fulfills.

## Passes are root-finding

"When can I work the ISS" is: when does *elevation(t)* cross the horizon
mask going up (AOS), peak (TCA), and cross going down (LOS)? skyfield's
`find_events` does this properly. But the algorithm is worth owning, so
`sky/passes.py` also carries `elevation_crossings()`: sample elevation on a
coarse grid, find sign changes of `(elevation − threshold)`, interpolate
linearly. The test suite cross-validates it against skyfield to within one
grid step — the from-scratch version isn't decoration, it's how you check a
library you don't understand yet. (It's also challenge c04a.)

Watch the edges: a pass already in progress at your window's start has no
rise event. Both implementations drop incomplete passes rather than invent
an AOS — and `predict_passes`' event-pairing guard (`rise → culminate → set`
or nothing) is where that policy lives.

Fun bug from this build: matching satellites by substring made `"iss"`
ambiguous — it also matches **SWISSCUBE**. Resolution order is now exact
NORAD id → exact name → word-prefix → substring (`match_satellite`). Every
name-lookup API eventually learns this lesson; ours learned it in a test.

## Doppler is a derivative

The shift is `-(range_rate / c) × frequency` — nothing more. Range rate is
how fast the slant range is changing: negative approaching (tune **high** at
AOS), zero at TCA (closest approach), positive receding (finish **low**).
ISS at 145.8 MHz swings about ±3.4 kHz, conveniently within an FM channel —
which is why your packet decodes work unadjusted while SSB birds need
constant retuning. `sky/doppler.py` computes it exactly (dot product of
relative position and velocity); challenge c04b rebuilds it from two range
samples, because *knowing it's just d(range)/dt* is the understanding.

## Determinism, again

Every orbital test pins `START = 2026-07-05T00:00Z` next to a committed TLE
snapshot (`fixtures/tle/amateur.tle`, 93 birds). Predicting from `now()` in
a test is the un-floored clock of Lesson 02 wearing a space suit. The TLE
fixture also means CI never touches Celestrak — the network seam
(`fetch_tle_text`) is injectable and mocked.

## Try it

```bash
.venv/bin/shack tles refresh          # daily timer does this in prod
.venv/bin/shack passes --sat iss --hours 24
.venv/bin/shack passes --sat ao-91 --min-el 30   # Arrow-antenna quality only
```
Then via MCP: *"When's the next good ISS pass, and what should I tune at AOS?"*
(`predict_passes` with `freq_hz=145800000` answers both halves.)

## Your challenge

`pytest -m challenge -k c04` — two functions in `challenges/c04_orbits.py`:

1. `elevation_crossings(samples, threshold)` — linear interpolation at the
   bracketing samples; incomplete passes dropped.
2. `doppler_from_ranges(t0, r0, t1, r1, freq_hz)` — finite-difference range
   rate → shift; one test checks you against the exact vector version on a
   real ISS pass.

## Further reading

- Kelso's Columns (TLE format & SGP4 history): <https://celestrak.org/columns/>
- skyfield's Earth-satellite docs: <https://rhodesmill.org/skyfield/earth-satellites.html>
- Why TLEs decay: SGP4 accuracy analysis, Vallado & Crawford (AIAA 2008-6770)
