# Lesson 01 — Daemons, databases, and stateless servers

*Milestone: M1 · Challenge: `challenges/c01_idempotency.py` · Run: `pytest -m challenge -k c01`*

## The inversion

Every agentic project you've built so far (kalshi-bot, prediction-pulse) had the same shape: **your code owns the loop, and the LLM is a component inside it.** You called `messages.create()`, handed Claude tools, and orchestrated.

An MCP server inverts that. Here, **Claude's client owns the loop, and your code is the component.** This repo contains zero LLM calls — grep it. What we ship is the *tool surface*: deterministic, testable functions that a model on the other side of a stdio pipe chooses to call. If you've ever written a REST API for an unknown frontend, this is that, except your consumer reasons about your docstrings.

Design consequence: everything you know about writing good tools for your own agents (clear names, prescriptive descriptions, typed schemas) now applies to code *other people's* agents will call.

## Why the radio doesn't live in the server

An MCP stdio server has the lifetime of a chat session. It launches when Claude Desktop starts a conversation and dies when it ends. If the server owned the RTL-SDR process, your APRS log would only fill while a chat window was open — and two simultaneous clients would fight over the dongle.

So we split along a classic seam:

- **Collectors** (systemd daemons) own hardware and run forever. They are the *data plane*.
- **The MCP server** is stateless: it reads what collectors wrote and enqueues commands for them. It is the *control surface*.
- **SQLite is the meeting point.** Not a message bus, not Redis — a single WAL-mode file both sides can safely share.

This is the same architecture as prediction-pulse (pollers write, dashboard reads), with one addition: the command queue flows *backward* through the same database. That's M5's story.

## WAL, and why one writer per table family

SQLite's write-ahead log lets readers proceed while a writer commits. It does **not** make concurrent writers free: writers still serialize, and a neglected WAL grows unboundedly. This is not theoretical — on the day this repo was scaffolded, a sibling project on the same machine had a **2.5 GB WAL against a 380 MB database**, and its fsync-heavy commit stream pinned the disk at 99% utilization with 183 ms write latencies. Creating this project's virtualenv — a 6.7 MB file copy — took over four minutes. That is what "the database is just a file" costs when you skip checkpoint discipline. Ours:

1. Each collector writes only its own tables (`aprs` writes `aprs_frames`, nobody else does).
2. The MCP server writes only `commands` and `captures`.
3. Transactions stay short; `wal_autocheckpoint` stays on; `busy_timeout` gives writers patience instead of exceptions.

## Idempotency: the ID *is* the design

APRS frames get digipeated — you will hear the same packet two or three times within seconds, via different paths. FT8 decoders occasionally emit duplicates. The MCP client may retry a tool call. If ingest isn't idempotent, every one of those becomes double data.

The fix costs one design decision: **derive the primary key from the content, then `INSERT OR IGNORE`.** A frame's identity is `sha256(source | info | 30-second-bucket)` — the same packet heard twice in a bucket is one row, no `SELECT`-then-`INSERT` race, no cleanup job.

Note what the 30-second bucket buys and costs: dedupe *within* a bucket, but the same beacon re-heard 31 s later is a new row (correct — it *was* transmitted again... or was it? Think about a frame arriving at second 29 vs 31). Every idempotency window has edges like this. Know where yours are.

## Your challenge

`pytest -m challenge -k c01` runs two tests against `challenges/c01_idempotency.py`, where two functions currently raise `NotImplementedError`:

1. `frame_id(source, info, received_at)` — the stable content hash. Match the reference behavior the tests describe (hint: `hashlib.sha256`, and the bucket is `int(timestamp / 30)`).
2. `ingest(conn, frame)` — idempotent insert returning whether a row was actually written (hint: `cursor.rowcount` after `INSERT OR IGNORE`).

The reference implementations live in `src/shack_mcp/` — the app works without your solutions. No peeking until green.

## Further reading

- SQLite WAL: <https://sqlite.org/wal.html>
- MCP architecture: <https://modelcontextprotocol.io/docs/concepts/architecture>
