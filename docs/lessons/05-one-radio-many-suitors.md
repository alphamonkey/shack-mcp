# Lesson 05 — One radio, many suitors: leases, preemption, and the command queue

*Milestone: M5 · Challenge: `challenges/c05_arbitration.py` · Run: `pytest -m challenge -k c05`*

## The problem

An RTL-SDR tunes one frequency at a time. The APRS collector wants it
forever; the scheduler wants it for exactly 6m44s starting at 05:23:10Z
when the ISS clears the horizon. Neither process can see the other's
intentions — except through the database. M5 is that negotiation.

## The priority lease

Every claim goes through one pure function, `lease_decision` (c05a):
grant if free, yours, or the holder's heartbeat went stale; **preempt** if
you outrank the holder; **wait** otherwise. Priorities are policy, in one
table: `sat_capture(90) > operator_manual(70) > aprs_ambient(50) >
hf_rotation(30)`. A satellite pass is unrepeatable for 90 minutes; ambient
APRS loses nothing by pausing — the numbers encode exactly that.

Two structural points worth stealing:

- **The decision is pure; the transaction is thin.** All the reasoning
  lives in a side-effect-free function you can table-test exhaustively;
  `acquire()` just wraps it in `BEGIN IMMEDIATE` so check-then-write is
  atomic. When logic and locking are entangled, neither is testable.
- **Stale-heartbeat steal is the backstop, not the mechanism.** Cooperative
  systems need an answer to "the cooperator died." Sixty seconds without a
  heartbeat and the lease is forfeit — which is why every holder touches
  its lease on the same cadence it heartbeats.

## Preemption is cooperative — and the bug that proved why it's hard

Nobody yanks a lease. The scheduler *asks*: it writes its name into the
lease row's mailbox columns and polls. The APRS collector checks the
mailbox every frame and idle tick, finishes nothing mid-frame, tears down
its own rtl_fm|direwolf chain, and releases. Clean.

Except the first implementation had a **livelock**, and the story is the
best thing in this milestone. On yield, `release()` deleted the lease row
— mailbox note included. The collector's very next loop iteration saw a
free device and re-acquired it *microseconds* later. The scheduler, polling
once a second, essentially never won the race: the low-priority process
politely yielded and then instantly stole the radio back, forever.

Two morals. First, the fix — **release becomes hand-off**: if a preempt
note is pending, `release()` transfers the lease directly to the requester
instead of deleting the row. The yielder's next acquire now sees "held by
someone who outranks me" and correctly waits. No race, no retry roulette.
Second, the test that caught it: the single-threaded unit test scripted
"yield, then resume" and passed happily, because a script can't race
itself. Only `tests/test_arbitration.py` — two real threads, real time,
real interleaving — exposed it. **Concurrency bugs live between the
lines your unit tests execute**; every scheduler needs at least one test
where the actual processes actually fight.

## The command queue: how a stateless server acts

The MCP server still writes only `commands` and `captures`. "Refresh the
TLEs" is a command row the scheduler claims (`BEGIN IMMEDIATE` again — two
ticks must not both grab it) and executes; `refresh_tles` finally exists
as a tool because M5 built the thing that fulfills it. Details that earn
their keep:

- **Idempotency keys** on both commands and captures: a retried tool call
  returns the same row. The model-facing consequence: retry storms
  can't double-book the radio.
- **TTLs**: a command nobody claimed in time expires instead of firing
  hours late. Its capture cousin: a capture whose window fully passed is
  marked `failed("missed")`, never recorded late — a WAV of empty sky
  labeled with a pass_id is a lie in the archive.
- **Overlap rejection at scheduling time** (c05b): half-open intervals,
  touching endpoints legal. The tool tells you *which* captures conflict —
  actionable errors, always.

## Watching it happen

```bash
.venv/bin/shack collect aprs        # terminal 1: ambient listener
.venv/bin/shack collect scheduler   # terminal 2: the suitor with priority
```
Then over MCP: `predict_passes("iss")` → pick one → `schedule_capture(...)`
→ watch `get_device_leases` during the pass: aprs holds → note appears →
hand-off → scheduler records → aprs reclaims. `list_captures` shows the
WAV. (Feed it back to `atest` and decode the ISS digipeater — the loop
closes.)

## Your challenge

`pytest -m challenge -k c05` — the two pure functions everything above
orbits: `lease_decision` (mind the exact-60s staleness boundary and the
"own lease while stale" case) and `overlaps` (touching endpoints do not
overlap — off-by-one country).

## Further reading

- Leases (Gray & Cheriton, 1989) — the original paper; our 60 s heartbeat
  is their "lease term" in miniature: <https://dl.acm.org/doi/10.1145/74850.74870>
- SQLite BEGIN IMMEDIATE semantics: <https://sqlite.org/lang_transaction.html>
