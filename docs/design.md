# shack-mcp — Build Plan

## Context

Portfolio + teaching project (not revenue-driven): an MCP server that lets Claude operate an amateur radio shack — query live APRS traffic, predict satellite passes, schedule SDR captures, and monitor FT8/WSPR band activity. Chosen because it hybridizes the operator's two portfolios (agentic engineering + SDR/ham) into something genuinely non-derivative, fills the biggest SDK gap (MCP server construction), and costs ~zero tokens to run. The build itself is pedagogical: every milestone ships a lesson doc and "challenge tests" the operator implements.

**New repo:** `/home/pi/Projects/shack-mcp` (greenfield).

## Locked decisions

- **v1 scope:** APRS (144.39, J-pole + RTL-SDR) · satellite pass prediction + capture scheduling (skyfield/sgp4, Celestrak TLEs) · band-aware FT8/WSPR HF monitor (long wire; RTL-SDR direct-sampling/upconverter preferred, HackRF as seam-swappable fallback). Roadmap (not v1): POCSAG, ADS-B, Meteor LRPT.
- **Architecture:** systemd **collector daemons** own the radios and write to **SQLite+WAL**; the **MCP server** (official Python `mcp` SDK / FastMCP, stdio) is stateless — reads data tables, writes only `commands`/`captures`. No LLM calls server-side; the model is the client (Claude Code + Claude Desktop, both demoed).
- **Replay mode is first-class:** recorded fixtures + a replay collector → full demo and CI with zero hardware.
- **Teaching layer:** `docs/lessons/NN-topic.md` per milestone + challenge tests (`pytest -m challenge`, excluded from default run). `src/` keeps working reference implementations; `challenges/` holds operator-facing stubs, so the app never breaks while the operator works a challenge.
- **House conventions inherited** from prediction-pulse/kalshi-edge: Python 3.13, `src/shack_mcp/` layout, pytest with `pythonpath=["src"]`, `typing.Protocol` seams + `make_*()` factories, config-from-env (python-dotenv, `.env.example` checked in), never commit `.env`/`*.db`/`*.wav`, `deploy/` systemd units, CLI entry point (`shack = "shack_mcp.main:cli"`), TDD, idempotent writes (INSERT OR IGNORE, stable IDs), short transactions + `wal_autocheckpoint` (the prediction-pulse WAL-ballooning lesson).

## Architecture

```
[RTL-SDR / HackRF]                     [Claude Code / Claude Desktop]
      │                                          │ stdio
 collector daemons (systemd)              MCP server (FastMCP, stateless)
 aprs / hfmonitor / scheduler / replay          │
      │ writes frames/spots/passes        reads tables; INSERTs into
      ▼        heartbeats, leases         commands + captures only
 ┌───────────── SQLite + WAL (shack.db) ─────────────┐
 │ aprs_frames spots tles passes captures commands   │
 │ devices leases collector_heartbeats               │
 └────────────────────────────────────────────────────┘
```

One writer per table family; MCP server writes only `commands`/`captures`; lease/command claims via `BEGIN IMMEDIATE` + `busy_timeout`.

## Milestones (each independently demoable)

**M1 — Scaffold + storage core.** Repo skeleton, `store/db.py` (WAL/idempotency, pattern from `prediction-pulse/src/pulse/store/db.py`), `models.py` dataclasses, `bandplan.py`, `config.py` (QTH grid/lat/lon, devices). CLI: `shack db init`, `shack status`. Also commit the design doc (this plan, adapted) to `docs/`. *Lesson 01: daemons, databases, and stateless servers.* Challenges: stable `frame_id()` hash; idempotent double-ingest.

**M2 — Replay collector + MCP server skeleton (zero-hardware demo).** JSONL fixtures + `collectors/replay.py` (scalable clock: 1x/60x/instant), `collectors/base.py` (run loop, heartbeat, SIGTERM), FastMCP `server/app.py`. Tools: `search_aprs`, `get_aprs_stations`; resource `shack://status`. `.mcp.json` + Claude Desktop config examples; `shack demo` one-liner. **This is the CI path and the README GIF.** *Lesson 02: MCP's three primitives.* Challenges: replay clock scaling; radius search SQL.

**M3 — Live APRS.** `radio/rtlfm.py` (subprocess adapter behind `AudioCapture` Protocol), `decode/direwolf.py` (`rtl_fm -f 144.39M -s 24000 - | direwolf …`, consume **KISS TCP :8001**, parse with `aprslib`), `collectors/aprs.py`, single-owner device lease, `deploy/shack-aprs.service`. Same M2 tools now serve real RF. *Lesson 03: RF → packets (AFSK1200, AX.25, KISS; why direwolf beats multimon-ng).* Challenges: KISS unescaping; APRS compressed-position decode.

**M4 — TLEs + pass prediction.** `sky/tle_source.py` (httpx + Celestrak, ETag caching — be polite, ~daily refresh), `sky/passes.py` (skyfield `find_events`), `sky/doppler.py`. Tools: `predict_passes`, `refresh_tles`; resource `shack://satellites`. *Lesson 04: orbits for programmers.* Challenges: AOS/LOS crossing finder; Doppler at TCA.

**M5 — Capture scheduling + hardware arbitration (flagship).** `commands/queue.py` (idempotency keys, TTL), `devices/leases.py` (priority leases, heartbeats, cooperative preemption with force-expiry on stale heartbeat), `collectors/scheduler.py` (preempt APRS → record WAV → release → APRS reclaims). Priorities: `sat_capture(90) > operator_manual(70) > aprs_ambient(50) > hf_rotation(30)`. Tools: `schedule_capture`, `cancel_capture`, `list_captures`, `get_device_leases`. Demo target: **ISS 145.825 packet capture** (safer than NOAA APT given fleet status; feeds back into the direwolf decoder). Stretch: pipe a NOAA WAV through the existing `aptdec` clone. *Lesson 05: one radio, many suitors.* Challenges: `acquire_lease()` priority matrix; capture-overlap detection.

**M6 — Band-aware FT8/WSPR monitor.** `radio/wavslice.py` — **continuous SDR stream, software-sliced WAVs at UTC slot boundaries** (never respawn per slot); `decode/jt9.py`/`decode/wsprd.py` behind a `SlotDecoder` Protocol; `collectors/hfmonitor.py` with band-rotation policy + `park`/`resume`. Tools: `search_spots`, `get_band_activity`, `park_band`, `resume_rotation`; resource `shack://bandplan`. *Lesson 06: weak-signal time-slotted modes (15-s slots, NTP, −20 dB SNR).* Challenges: `next_slot_start()` edge cases; rotation policy.

**M7 — Prompts + polish + community docs.** MCP prompts: `whats_on_the_air`, `plan_satellite_work`, `band_conditions_report`, `shack_health_check`; resource `shack://station` (QTH, antennas, radios). README (badges, diagram, zero-hardware demo GIF), CONTRIBUTING (roadmap: POCSAG/ADS-B/LRPT as community entry points), `docs/lessons/00-index.md`. *Lesson 07: shipping an MCP server.* Challenges: health-check staleness heuristics; Maidenhead grid → lat/lon.

Ordering: M1→M2 first (demo/CI/teaching skeleton before any hardware). M3, M4 independent after M2; M5 needs M3+M4; M6 needs only M2; M7 last.

## MCP surface (v1 summary)

12 tools (queries: `search_aprs`, `get_aprs_stations`, `search_spots`, `get_band_activity`, `predict_passes`; control: `refresh_tles`, `schedule_capture`, `cancel_capture`, `list_captures`, `park_band`, `resume_rotation`, `get_device_leases`) · 4 resources (`shack://status|station|bandplan|satellites`) · 4 prompts. All control tools return `command_id` and accept an `idempotency_key`. Using all three MCP primitives is itself a teaching point.

## Schema (sketch)

`aprs_frames` (PK sha256(source|info|30s-bucket) — digipeat dedupe) · `spots` (PK sha256(mode|slot|dial|message)) · `tles` (UNIQUE(norad_id, epoch)) · `passes` (PK norad:aos-minute) · `captures` (UUID + UNIQUE idempotency_key, status CHECK) · `commands` (idempotency_key, target, verb, status, TTL) · `devices` · `leases` (one row per device; preemption mailbox columns) · `collector_heartbeats`.

## Toolchain

- **APRS:** direwolf 1.7 (installed) via KISS TCP; `aprslib` (pip) for parsing. multimon-ng gets a "why not" paragraph in Lesson 03.
- **FT8/WSPR:** wsjtx's `jt9` / `wsprd` CLIs on slot-aligned 12 kHz WAVs (`apt install wsjtx` — drags Qt, acceptable). `ft8_lib` noted as fixture-generator fallback only.
- **SDR:** `rtl_fm` for all RTL-SDR paths (`apt install rtl-sdr` — currently only librtlsdr present). HackRF deferred behind the `AudioCapture` seam.
- **Orbits:** `skyfield` + `sgp4` from pip (not the cloned C++ repo).
- **Everything decoder/SDR is subprocess behind Protocol seams** (`AudioCapture`, `FrameSource`, `SlotDecoder`) with `make_*()` factories gating live vs replay.

## Repo layout

```
shack-mcp/
├── pyproject.toml  README.md  CLAUDE.md  .env.example  .gitignore
├── .github/workflows/ci.yml          # pytest, replay mode, no hardware
├── deploy/shack-{aprs,hfmonitor,scheduler,replay}.service
├── docs/lessons/00-index.md … 07-shipping-mcp.md
├── fixtures/{aprs,ft8,tle,kiss}/
├── challenges/c01_… (operator stubs; src keeps reference impls)
├── src/shack_mcp/
│   ├── main.py  config.py  models.py  bandplan.py
│   ├── store/  commands/  devices/  collectors/  radio/  decode/  sky/  server/
└── tests/ (+ tests/challenges/, pytest -m challenge)
```

## Risks (flagged to operator)

1. Missing packages: `rtl-sdr` CLI tools and `wsjtx` need apt installs (README prerequisites; replay masks for CI).
2. HackRF on HF: 8-bit ADC + long wire ⇒ overload risk. Plan HF around RTL-SDR v3 direct sampling or upconverter (config gets an IF-offset + ppm knob).
3. FT8 timing needs NTP (chrony) within ~1 s; verify jt9 decode wall-time < 15 s on this laptop.
4. NOAA APT fleet shaky — ISS packet is the scheduled-capture demo star; verify NOAA-19 before featuring it.
5. Cooperative preemption: heartbeat force-expiry is essential; budget USB re-open latency (~1–2 s) into capture lead time.
6. Celestrak etiquette: ETag caching, ~daily refresh, fixtures snapshot.

## Verification

- **Every milestone:** `pytest` green in replay mode (no hardware) — this is also CI.
- **M2:** `shack demo` + attach from Claude Code (`claude mcp add`) and Claude Desktop; ask "who's been heard on 2m in the last hour?" against replayed traffic.
- **M3 (live):** J-pole + RTL-SDR, real APRS frames within minutes; "furthest station heard today."
- **M5:** replay-safe arbitration demo (schedule capture 2 min out, watch `shack://status` show APRS yield → capture → resume); live ISS pass capture when schedule allows.
- **M6 (live):** park 20 m during daylight, expect FT8 decodes; "which bands are open?"
- **Challenge loop:** operator runs `pytest -m challenge`, implements stubs until green.

## First session scope

M1 + M2 (scaffold → zero-hardware MCP demo working in both clients), including Lessons 01–02 and their challenge tests. Hardware milestones follow in later sessions once `rtl-sdr`/`wsjtx` are installed.
