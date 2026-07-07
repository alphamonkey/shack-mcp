# Lesson 06 — Weak-signal time-slotted modes: FT8, WSPR, and the tyranny of the clock

*Milestone: M6 · Challenge: `challenges/c06_slots_and_rotation.py` · Run: `pytest -m challenge -k c06`*

## The deal FT8 makes

FT8 trades everything for sensitivity: 13 characters per 15-second slot,
transmissions locked to UTC boundaries (:00/:15/:30/:45), and in exchange
it decodes at −20 dB SNR — signals you cannot hear as anything but band
noise. WSPR pushes further: 2-minute slots, −28 dB, and the "message" is
just callsign + grid + power. The engineering consequence: **the wall
clock is part of the modem.** A station whose clock is 3 s off transmits
into the middle of everyone's decode window and simply doesn't exist.
Hence `chrony` in the service unit's prerequisites, and hence risk #3
from the design doc: verify jt9 decodes in under 15 s of wall time, or
the monitor falls behind one slot per slot.

## One stream, sliced — never respawned

`radio/wavslice.py` is the milestone's architectural rule: the SDR stream
runs continuously and software cuts it at slot boundaries. Respawning
rtl_fm per slot would cost a second of USB re-open at every boundary —
right where the next transmission starts. Alignment is hybrid: anchor
*once* against the wall clock (discard samples until the next boundary),
then count frames forever after — 12 000 frames is a second because the
dongle says so. Crystal ppm drift over a two-minute dwell is milliseconds;
FT8's ±2 s DT tolerance yawns at it. The `DT` column jt9 prints is this
whole story in one number: how far each station's clock is from yours.

Partial slots are dropped, never decoded: a truncated slot decodes as
silence and would quietly report "band closed" when the truth was "we
stopped listening." Same honesty rule as M5's missed captures.

## Parsers are the seam, binaries are a detail

`jt9` and `wsprd` (from wsjtx) do the DSP; our adapters are argv + a pure
parser, so the whole suite runs without wsjtx installed — same pattern as
direwolf in M3, same reason: **the parser is where your bugs live, so
that's what gets tested.** Two field-worthy parsing traps already
embedded: `RR73` is deliberately grid-*shaped* (a real Maidenhead square
in the Arctic Ocean chosen *because* nobody transmits from it) but is a
sign-off, not a locator — special-cased, with a test. And the sender of a
directed message is the *last* callsign-shaped token, not the first
("W1ABC K6XYZ R-07" is K6XYZ talking).

## Rotation is policy; policy is a pure function

Which band to listen on is one line of arithmetic
(`rotation_band`, challenge c06b): walk the band list, dwell N slots per
band, wrap forever — unless the operator parked. `park_band`/
`resume_rotation` arrive as commands through the same queue M5 built,
claimed between slots, so "sit on 20m for a while" is an MCP tool call
with an audit trail. The monitor runs at the bottom of the priority
ladder (`hf_rotation=30`): it yields to everything, asks nothing, and
fills the spots table whenever nobody better wants the radio.

## What the spots table buys

`get_band_activity` turns raw decodes into the question hams actually
ask — *which bands are open?* — with evidence: decode counts, distinct
stations, best SNR, per band and mode. Every spot is idempotent
(`sha256(mode|slot|dial|message)`), so overlapping decodes, restarts, and
replays can't double-count. And because dedupe ignores *audio* frequency,
the same station decoded via two different audio offsets in one slot is
still one spot — the RF truth, not the DSP's opinion.

## Going live (operator checklist)

```bash
sudo apt install wsjtx          # drags Qt; jt9 + wsprd are what we want
chronyc tracking                # offset must be well under a second
.venv/bin/shack collect hfmonitor
```
Then over MCP: *"which bands are open?"* — and mind the tool docstring's
warning: an empty answer usually means the monitor isn't running, not
that the ionosphere quit. HF on the RTL-SDR needs direct sampling or the
upconverter (design risk #2); the long wire feeds whichever dongle you
dedicate — this is where your multi-dongle question from the other night
becomes practical, one `.env` per service.

## Your challenge

`pytest -m challenge -k c06` — two pure functions:

1. `next_slot_start(t, slot_s)` — boundary edge cases: exactly-on-boundary
   is *now*, one microsecond late waits a full slot, WSPR's 120 s slots
   land on even minutes.
2. `rotation_band(bands, slot_index, dwell_slots, parked)` — dwell math,
   wraparound, park override.

## Further reading

- The FT8 protocol paper (Taylor, Franke, Somerville — QEX 2017):
  <https://wsjt.sourceforge.io/FT4_FT8_QEX.pdf>
- WSPRnet (what everyone else heard): <https://wsprnet.org>
- Why RR73 is a real grid square nobody lives in: look up where RR73 is.
