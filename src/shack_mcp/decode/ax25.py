"""AX.25 frame handling: addresses, UI-frame -> TNC2 text, FCS framing.

Two deliberately separate concerns live here:

- `ax25_to_tnc2()` — the live-chain seam. direwolf hands us raw AX.25 over
  KISS; we render it as TNC2 monitor text and feed the *same* `parse_tnc2`
  the replay path uses. Only UI frames with PID 0xF0 (no layer 3) qualify:
  APRS rides exactly there. NET/ROM (PID 0xCF), connected-mode traffic,
  and other control frames return None.

- `split_fcs_stream()` — for importing raw captures that are just AX.25
  frames back-to-back, each trailed by its 2-byte FCS, with no delimiters.
  Such a stream is not self-describing; the only way back in is to slide a
  candidate boundary and check the CRC. Lesson 03 contrasts this with KISS.

Address octets are the famous part: every callsign character is shifted
left one bit so the hardware can use bit 0 as the "last address" flag.
Bit 7 of the SSID octet is C (command/response) on dest/src but H
(has-been-digipeated) on digipeater addresses — same bit, different name.
"""

CONTROL_UI = 0x03
PID_NO_L3 = 0xF0  # "no layer 3" — where APRS lives
MIN_UI_FRAME = 16  # dest(7) + src(7) + control + pid, empty info allowed
MAX_DIGIS = 8

_ADDR_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ")


def decode_address(addr: bytes) -> tuple[str, int, bool]:
    """One 7-octet address field -> (callsign, ssid, top-bit).

    The top bit of the SSID octet is returned raw; whether it means C or H
    depends on the field's position in the frame (caller's problem).
    """
    if len(addr) != 7:
        raise ValueError(f"AX.25 address is 7 octets, got {len(addr)}")
    call = "".join(chr(b >> 1) for b in addr[:6]).rstrip()
    ssid = (addr[6] >> 1) & 0x0F
    return call, ssid, bool(addr[6] & 0x80)


def encode_address(
    call: str, ssid: int = 0, last: bool = False, hbit: bool = False
) -> bytes:
    """Inverse of decode_address. Reserved SSID bits set per convention."""
    field = bytearray((ord(c) << 1) for c in call.ljust(6)[:6].upper())
    field.append(0x60 | (ssid << 1) | int(last) | (0x80 if hbit else 0))
    return bytes(field)


def _split_call(text: str) -> tuple[str, int, bool]:
    """'W6PW-3*' -> ('W6PW', 3, True). Star = H bit, TNC2 style."""
    starred = text.endswith("*")
    call, _, ssid = text.rstrip("*").partition("-")
    return call, int(ssid or 0), starred


def _format_call(call: str, ssid: int) -> str:
    return call if ssid == 0 else f"{call}-{ssid}"


def encode_ui_frame(
    source: str, dest: str, path: list[str], info: bytes, pid: int = PID_NO_L3
) -> bytes:
    """Build a UI frame — used by tests and fixture generation, not on air."""
    s_call, s_ssid, _ = _split_call(source)
    d_call, d_ssid, _ = _split_call(dest)
    frame = bytearray(encode_address(d_call, d_ssid))
    frame += encode_address(s_call, s_ssid, last=not path)
    for i, hop in enumerate(path):
        call, ssid, starred = _split_call(hop)
        frame += encode_address(call, ssid, last=(i == len(path) - 1), hbit=starred)
    frame += bytes([CONTROL_UI, pid]) + info
    return bytes(frame)


def ax25_to_tnc2(frame: bytes) -> str | None:
    """Render a UI/PID-F0 frame as TNC2 monitor text; None for anything else."""
    if len(frame) < MIN_UI_FRAME:
        return None
    dest = decode_address(frame[0:7])
    src = decode_address(frame[7:14])

    digis: list[tuple[str, int, bool]] = []
    i = 14
    if not frame[13] & 0x01:  # source isn't the last address: digis follow
        while True:
            if i + 7 > len(frame) or len(digis) == MAX_DIGIS:
                return None
            digis.append(decode_address(frame[i : i + 7]))
            i += 7
            if frame[i - 1] & 0x01:
                break

    if i + 2 > len(frame):
        return None
    control, pid = frame[i], frame[i + 1]
    if control & ~0x10 != CONTROL_UI or pid != PID_NO_L3:  # ~0x10: ignore P/F bit
        return None
    info = frame[i + 2 :].decode("latin-1")

    # TNC2 marks the most recent hop that actually repeated us with '*'.
    starred = max((k for k, d in enumerate(digis) if d[2]), default=None)
    hops = [
        _format_call(call, ssid) + ("*" if k == starred else "")
        for k, (call, ssid, _) in enumerate(digis)
    ]
    path = "," + ",".join(hops) if hops else ""
    return f"{_format_call(*src[:2])}>{_format_call(*dest[:2])}{path}:{info}"


def _crc_step(reg: int, byte: int) -> int:
    reg ^= byte
    for _ in range(8):
        reg = (reg >> 1) ^ 0x8408 if reg & 1 else reg >> 1
    return reg


def crc16_x25(data: bytes) -> int:
    """CRC-16/X-25 — the AX.25 FCS. crc16_x25(b'123456789') == 0x906E."""
    reg = 0xFFFF
    for b in data:
        reg = _crc_step(reg, b)
    return reg ^ 0xFFFF


def _plausible_frame_start(data: bytes, i: int) -> bool:
    """Cheap gate before CRC-scanning: do 14 octets of shifted address fit here?"""
    if len(data) - i < MIN_UI_FRAME + 2:
        return False
    for off in (0, 7):  # dest, source callsign octets
        for b in data[i + off : i + off + 6]:
            if b & 0x01 or chr(b >> 1) not in _ADDR_CHARS:
                return False
    return not data[i + 6] & 0x01  # dest is never the last address


def split_fcs_stream(data: bytes) -> list[bytes]:
    """Split back-to-back <AX.25 frame><FCS little-endian> with no delimiters.

    There is no length field: the boundary is *found* by growing a candidate
    frame until its CRC matches the two bytes that follow. On a mismatch
    (noise, truncation) we resync by sliding one byte forward.
    """
    frames: list[bytes] = []
    i, n = 0, len(data)
    while i + MIN_UI_FRAME + 2 <= n:
        if not _plausible_frame_start(data, i):
            i += 1
            continue
        reg, end, found = 0xFFFF, i, False
        while end < n - 2:
            reg = _crc_step(reg, data[end])
            end += 1
            if end - i >= MIN_UI_FRAME and (reg ^ 0xFFFF) == (
                data[end] | (data[end + 1] << 8)
            ):
                frames.append(data[i:end])
                i = end + 2
                found = True
                break
        if not found:
            i += 1
    return frames
