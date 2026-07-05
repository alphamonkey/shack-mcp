# Lesson 02 — MCP's three primitives, and replay-first design

*Milestone: M2 · Challenge: `challenges/c02_replay_and_radius.py` · Run: `pytest -m challenge -k c02`*

## Tools, resources, prompts

MCP gives a server three ways to surface capability, and they map to who initiates:

| Primitive | Initiated by | Our examples |
|---|---|---|
| **Tool** | the model, mid-reasoning | `search_aprs`, `get_aprs_stations` |
| **Resource** | the client app (attached as context) | `shack://status`¹ |
| **Prompt** | the user (a canned workflow) | `whats_on_the_air` (M7) |

¹ *Since M3, status is also mirrored as the `get_shack_status` tool — see the field notes below for why the pure taxonomy lost that argument.*

Most servers ship only tools. Using all three is a design statement: *tools* for parameterized questions the model formulates itself, *resources* for ambient context that should be cheap to attach ("what state is the shack in?"), *prompts* for repeatable operator workflows that deserve a name. When you design your next agent system, this taxonomy — model-initiated vs app-attached vs user-invoked — is worth stealing even outside MCP.

## Docstrings are the API

Look at `server/app.py`: the tool docstrings say *when* to call each tool, not just what it does ("Call this for overview questions... instead of search_aprs"). That's not documentation courtesy. The docstring is literally what the model reads when deciding whether and how to call you. Vague descriptions produce tools that never get called, or get called with garbage. You already learned this tuning your own agents from the inside; MCP makes you apply it from the outside.

## Statelessness as a feature

The server opens a fresh SQLite connection per call and holds nothing in memory. This is what makes "the model can restart the conversation, the client can respawn the server, three clients can connect at once" all non-events. Any state worth having lives in the DB, written by collectors. If you feel the urge to add a module-level cache to the server: that urge is the architecture trying to erode.

## Replay-first: why the demo is also the test suite

The replay collector feeds *TNC2 text* through the exact parser the live KISS chain will use in M3 — fixtures enter the pipeline at the earliest practical seam. Consequences:

- CI needs no hardware, no license, no antenna.
- A GitHub visitor gets the full experience in ninety seconds.
- When live decode breaks in M3, you can bisect: same parser green on fixtures? Then the bug is upstream in RF/audio, not parsing.

## The subtle bit: deterministic dedupe

Frame identity hashes a 30-second time bucket (Lesson 01). The fixture contains digipeated duplicates 5.5 s apart — whether both copies land in the *same* bucket depends on where the bucket boundary falls, which depends on when you run the replay. Unhandled, the demo would nondeterministically show 18 or 19 rows.

The fix is one line in `collectors/replay.py`: the replay timeline is end-anchored to a timestamp **floored to a 30-second boundary**, pinning every fixture frame to a fixed position inside its bucket. Determinism in tests isn't found, it's *designed*. When a test of yours flakes, look for the un-floored clock.

## Field notes, one week in

Two real client failures during M3's first days on air, both fixed at the schema layer — worth more than the taxonomy above:

**1. Nobody reads resources.** With the dongle deliberately unplugged, a Claude Code instance asked "is the shack up?" reached for `lsusb` before MCP. Models treat *tools* as things they do and *resources* as furniture the app may or may not have put in the room. The taxonomy is still right — resources are app-attached context — but operationally critical state can't live only there. Status is now deliberately **both**: the `shack://status` resource for ambient attachment, and a `get_shack_status` tool (with a "call this FIRST, before ps/lsusb" docstring) for model-initiated checks. If your server has one piece of state that answers "is anything wrong?", mirror it as a tool.

**2. Unknown arguments must fail loudly.** The server's own author queried `search_aprs` with `hours=10` two days after writing it — the parameter is `since_hours`, and the SDK's generated pydantic models default to silently *ignoring* unknown fields. Result: the 1-hour default answered a 10-hour question with plausible, wrong data, and nothing flagged it. `app.py` now rebuilds every tool's argument model with `extra="forbid"`. The general rule: a model-facing API will be called from memory, by something that half-remembers the schema, forever. Design for that caller — reject what you don't recognize, because "ignored" is indistinguishable from "worked".

## Your challenge

`pytest -m challenge -k c02` — two functions in `challenges/c02_replay_and_radius.py`:

1. `sleep_intervals(offsets, speed)` — the replay clock scaling (speed 0 = instant).
2. `stations_within(conn, lat, lon, radius_km, since)` — the radius search: SQL bounding-box prefilter, then exact haversine. The bounding box is the interesting half: why prefilter at all, and why does the longitude delta need `cos(lat)`?

## Further reading

- MCP server concepts: <https://modelcontextprotocol.io/docs/concepts/>
- The haversine formula (and why not Euclidean on lat/lon): <https://en.wikipedia.org/wiki/Haversine_formula>
