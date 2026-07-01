# CLAUDE.md — shack-mcp

An MCP server that lets Claude operate an amateur radio shack. Portfolio + **teaching** project — not revenue-driven. The full approved design lives in `docs/design.md`; read it before big changes.

## Engineering Law (inherited from prediction-pulse / kalshi-edge)

- **Deterministic everything.** This repo contains *zero* LLM calls — the model is the MCP client. Collectors and server are plain deterministic Python.
- **Collector daemons own hardware; MCP server is stateless.** The server reads data tables and writes only `commands`/`captures`. Never let the server touch a radio directly.
- **One writer per table family.** Collectors write their own tables; lease/command claims use `BEGIN IMMEDIATE` + `busy_timeout`. Keep transactions short; `wal_autocheckpoint` stays configured (a sibling project once grew a 2.4 GB WAL).
- **Idempotency:** stable IDs (content hashes, idempotency keys) + `INSERT OR IGNORE`. A retried tool call must never double-schedule a capture.
- **Replay-first:** every feature must work against fixtures with no hardware (`SHACK_MODE=replay`). CI runs this way.
- **TDD.** Tests first, always. Never commit `.env`, `*.db`, `*.wav`.
- **Protocol seams** (`AudioCapture`, `FrameSource`, `SlotDecoder`) with `make_*()` factories gating live vs replay. Decoders/SDRs are external binaries behind subprocess adapters.

## Teaching layer — do not break this

- Each milestone ships `docs/lessons/NN-topic.md` and **challenge tests** (`pytest -m challenge`, excluded from the default run via addopts).
- Challenge tests import from `challenges/` (operator-facing stubs raising `NotImplementedError`). Reference implementations live in `src/` so the app keeps working while the operator works a challenge. Never "fix" a challenge stub — that's the operator's homework.

## Conventions

Python 3.13, `src/shack_mcp/` layout, pytest with `pythonpath=["src"]`, config-from-env via `config.py` + python-dotenv, CLI `shack` (`shack_mcp.main:cli`), systemd units in `deploy/` (unit-file changes need manual copy + `daemon-reload`; code changes just need restart).

## Hardware context (operator's bench)

Laptop (username `pi` is cosmetic — this is not a Pi). RTL-SDR dongles, HackRF (HF fallback only — 8-bit ADC overload risk on the long wire), VHF/UHF scanner, 2m J-pole on roof (APRS/ISS star), Arrow yagi (handheld, attended passes only), HF long wire. `direwolf` 1.7 and `multimon-ng` installed; `rtl-sdr` CLI tools and `wsjtx` (jt9/wsprd) **not yet installed** — needed from M3/M6.

## Milestone map

M1 storage core → M2 replay + MCP skeleton (zero-hardware demo, CI path) → M3 live APRS → M4 TLE/passes → M5 capture scheduling + hardware arbitration (flagship) → M6 FT8/WSPR monitor → M7 prompts/polish. Detail in `docs/design.md`.
