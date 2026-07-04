# Lesson 03 — RF → packets: AFSK, AX.25, KISS, and two ways to frame a byte stream

*Milestone: M3 · Challenge: `challenges/c03_kiss_and_ax25.py` · Run: `pytest -m challenge -k c03`*

## The chain, and where our code starts

```
antenna → rtl_fm → direwolf → KISS TCP :8001 → deframer → AX.25→TNC2 → parse_tnc2 → SQLite
          (NBFM      (AFSK1200                  ┗━━━━━━━━━━━ ours ━━━━━━━━━━━━━┛
           demod)     modem + framing + CRC)
```

`rtl_fm` turns RF into demodulated audio (raw 16-bit PCM on stdout — zero Python in the sample path). direwolf turns audio into error-checked AX.25 frames. Everything after that is this repo, and — the M2 payoff — it converges on the *same* `parse_tnc2` the replay collector uses. When live decode misbehaves, replay green means the bug is upstream of parsing. That bisection was designed, not lucky.

## AFSK1200: 1980s modems, still on the air

APRS on 2 m is Bell 202: 1200 baud audio frequency-shift keying, mark 1200 Hz, space 2200 Hz. It's a telephone modem standard from 1976 riding an FM voice channel — which is why any $30 dongle and any HT can receive it. Slow, robust, and *audible*: pipe `rtl_fm` to your speakers and you can literally hear the packets you're about to decode.

**Why direwolf and not multimon-ng?** multimon-ng demodulates; direwolf is a *TNC*. It does proper DSP (multiple demodulator profiles, PLL symbol recovery — it decodes packets multimon drops), verifies the FCS so we never see corrupted frames, and — decisive for our architecture — serves decoded frames over KISS TCP so the collector attaches like a client instead of scraping stdout. It also does the transmit side, which M5's ISS work will want.

## AX.25 addresses: why every byte is doubled

Look at real bytes from an old Mendocino capture (they're in `tests/test_ax25.py`):

```
ae 6c a0 96 a8 40 61   →   W6PKT
```

`0xae >> 1 = 0x57 = 'W'`, `0x6c >> 1 = '6'`… every callsign character is shifted left one bit. The freed-up bit 0 is the **extension bit**: 0 means "another address follows", 1 means "I'm the last one". A 1970s shift-register could walk the address list without any length field. The SSID octet packs more flags: bits 1–4 are the SSID (`W6PKT-10`), and the top bit is C (command/response) on destination/source but **H — has-been-digipeated** — on digipeater addresses. Same bit, different meaning, purely by position. That H bit is the `*` you see in `WIDE1-1*`, and it's how `frame_id`'s path-free hash dedupes a packet heard direct and via a digi.

The protocol identifier (PID) byte matters too: APRS lives in UI frames with PID `0xF0` ("no layer 3"). The same capture is full of PID `0xCF` — NET/ROM node broadcasts from the SKUNK node. Same modem, same AX.25, entirely different network stack. `ax25_to_tnc2()` returns `None` for those, and `shack fixtures import` reports them honestly instead of pretending everything is APRS.

## Framing, twice: delimited vs self-delimiting

M3 forced us to solve "where does one frame end?" two different ways — worth comparing, because you will meet both shapes for the rest of your career:

**KISS is delimiter-framed.** Frames are wrapped in FEND (0xC0) bytes; a literal 0xC0 in the payload is escaped as FESC TFEND. Cheap, streamable, and the reason `KissDeframer.feed()` must survive a frame split at *any* byte boundary — TCP does not respect your framing (`tests/test_kiss.py` splits a frame at every possible cut point; steal that test idea).

**The old capture file is not framed at all.** It's bare AX.25 frames back to back, each trailed by its 2-byte FCS (CRC-16/X-25). No delimiters, no length fields. The only way back in is `split_fcs_stream()`: grow a candidate frame byte by byte until the CRC over it matches the two bytes that follow, then resync. A 1-in-65536 false-positive rate per guess, cut further by a plausibility check on the address field. It recovered 249 of 249 frames from the real dump — but understand it for what it is: forensics, not a protocol. If you're ever designing a wire format and are tempted to skip framing because "the parser can figure it out" — this is the code you're sentencing someone to write.

## The operational bits

- **A quiet band must not look like a dead collector.** `KissTcpFrameSource` yields `None` idle ticks between frames so `AprsCollector` heartbeats even when nobody's transmitting. Silence is data; absence of heartbeat is an alarm. (This distinction is the difference between "the band is dead tonight" and "the dongle fell out of the USB port" in `shack://status`.)
- **The lease is taken before the dongle.** One RTL-SDR tunes one frequency; the collector claims `rtlsdr-0` inside `BEGIN IMMEDIATE` and refuses to start if a live owner holds it. A stale heartbeat (crashed owner) is stolen. M5 builds priorities and cooperative preemption on exactly this row.
- **direwolf runs on our config, never yours.** Every ham has a `~/direwolf.conf`; ambient config that silently repoints audio devices is how 2 a.m. debugging sessions are born. The decoder writes an explicit minimal config each start (and pins direwolf 1.7's quirk of keeping port 8001 open alongside a custom KISSPORT).
- **The flagship test transmits nothing.** `tests/test_live_chain.py` uses direwolf's own `gen_packets` to synthesize real AFSK1200 audio, pipes it through a real direwolf, and lands rows in SQLite through the full production path. CI proves the entire chain minus the antenna.

## Your challenge

`pytest -m challenge -k c03` — two functions in `challenges/c03_kiss_and_ax25.py`:

1. `kiss_unescape(data)` — mind the cascade test: a substitution's output must not be re-examined.
2. `decode_address(addr)` — the bit-shift, the SSID, the H bit. The acceptance vectors are real W6PKT bytes off the air.

*(The original plan said "compressed-position decode" here; swapped deliberately — aprslib already owns position parsing and re-implementing it teaches less than the address encoding your own dumps exercise.)*

## Going live (operator checklist)

```bash
sudo apt install rtl-sdr        # rtl_fm et al. — librtlsdr alone isn't enough
# dongle in, J-pole connected, then:
.venv/bin/shack collect aprs    # foreground first; systemd unit in deploy/ after
```
Or point the collector at any existing TNC: `shack collect aprs --kiss 127.0.0.1:8001`.
Got old packet dumps? `shack fixtures import <file>` — it prints a privacy reminder before you commit anyone's callsigns.

## Further reading

- direwolf User Guide (the KISS/AGW chapters): <https://github.com/wb2osz/direwolf/tree/master/doc>
- AX.25 v2.2 spec: <https://www.tapr.org/pdf/AX25.2.2.pdf>
- The KISS protocol (Chepponis & Karn, 1987): <http://www.ka9q.net/papers/kiss.html>
