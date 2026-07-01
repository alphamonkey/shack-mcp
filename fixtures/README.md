# Fixtures

Recorded/synthetic decode data driving replay mode, the demo, and CI.

## aprs/*.jsonl

One JSON object per line:

- `t_offset_s` — seconds since replay start (scaled by `SHACK_REPLAY_SPEED`)
- `tnc2` — the frame in TNC2 monitor format (`SRC>DEST,PATH:info`), exactly what
  aprslib parses. Fixtures enter the pipeline at the same point live KISS frames
  do, so replay exercises the real parse path.

`bay_hour.jsonl` is synthetic but realistic Bay Area traffic: a WX station, a
digipeater, two mobiles, a hiker, and a high-altitude balloon. Lines 2–3 and
14–15 are the *same* frame heard direct and via digipeat within one 30-second
bucket — they must dedupe to a single row each (Lesson 01).

Callsigns are plausible-format placeholders, not real operators' data.
