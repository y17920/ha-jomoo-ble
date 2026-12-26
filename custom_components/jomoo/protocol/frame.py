"""Frame codec for the JOMOO 0xF3F4 BLE protocol.

Frame layout (see ``src/utils/bluetooth/toilet/ToiletController.js``)::

    0xF3 0xF4  len  src  dst  cmd  payload...  checksum  0xFC

``len`` is the total frame length minus four, and ``checksum`` is the low byte
of the sum of every byte from ``len`` up to (excluding) the checksum itself.

Writes are raw by default. Optional escaping applies only to the frame body,
never the fixed tail. Notifications may use either encoding.
"""

from __future__ import annotations

import logging

from ..const import (
    ADDR_APP,
    ADDR_TOILET,
    ESCAPE_MAP,
    FRAME_ESCAPE,
    FRAME_HEADER,
    FRAME_TAIL,
)

_LOGGER = logging.getLogger(__name__)

MIN_FRAME_LENGTH = 8  # header(2) + len + src + dst + cmd + checksum + tail


class FrameError(ValueError):
    """Raised when a frame cannot be encoded."""


def checksum(data: bytes | bytearray) -> int:
    """Return the frame checksum of *data* (``len`` .. last payload byte)."""
    return sum(data) & 0xFF


def escape(payload: bytes) -> bytes:
    """Escape ``0xFC``/``0xFD`` bytes as ``0xFD 0x01``/``0xFD 0x02``."""
    out = bytearray()
    for byte in payload:
        if byte in ESCAPE_MAP:
            out.extend((FRAME_ESCAPE, ESCAPE_MAP[byte]))
        else:
            out.append(byte)
    return bytes(out)


def unescape(payload: bytes) -> bytes:
    """Reverse :func:`escape`; invalid sequences are kept verbatim."""
    out = bytearray()
    index = 0
    length = len(payload)
    while index < length:
        byte = payload[index]
        if byte == FRAME_ESCAPE and index + 1 < length:
            following = payload[index + 1]
            if following in (0x01, 0x02):
                out.append(FRAME_TAIL if following == 0x01 else FRAME_ESCAPE)
                index += 2
                continue
        out.append(byte)
        index += 1
    return bytes(out)


def encode_frame(
    cmd: int,
    payload: bytes = b"",
    src: int = ADDR_APP,
    dst: int = ADDR_TOILET,
    *,
    escaped: bool = False,
) -> bytes:
    """Build a protocol frame for *cmd* with *payload*.

    The mini program writes every frame verbatim (``writeCommand`` passes the
    raw ``ArrayBuffer`` to ``wx.writeBLECharacteristicValue``), so escaping is
    opt-in and off by default: an escaped ``0xFC`` tail adds a byte the device
    does not expect and gets the whole frame dropped.
    """
    if not 0 <= cmd <= 0xFF:
        raise FrameError(f"invalid command byte: {cmd}")
    # total = 2 (header) + 4 (len/src/dst/cmd) + payload + 2 (checksum/tail)
    total = len(payload) + 8
    body = bytes((total - 4, src, dst, cmd)) + bytes(payload)
    body = body + bytes((checksum(body),))
    frame = bytes(FRAME_HEADER) + body + bytes((FRAME_TAIL,))
    if not escaped:
        return frame
    # The length byte stays unescaped and keeps counting the *unescaped*
    # payload, so the receiver knows exactly how many bytes to expect;
    # escape the body and checksum but keep the delimiter literal.
    return frame[:3] + escape(frame[3:-1]) + frame[-1:]


def _decode_one(frame: bytes) -> tuple[int, bytes] | None:
    """Validate and decode one complete, unescaped frame."""
    if len(frame) < MIN_FRAME_LENGTH or frame[-1] != FRAME_TAIL:
        return None
    if frame[2] != len(frame) - 4:
        return None
    if checksum(frame[2:-2]) != frame[-2]:
        return None
    return frame[5], bytes(frame[6:-2])


def _unescape_frame(frame: bytes, tail_index: int = -1) -> bytes | None:
    """Rebuild an escaped frame.

    ``len`` counts the payload after unescaping, so the body is decoded and
    the length byte is checked against it.  ``tail_index`` allows a caller to
    drop trailing bytes that were cut at the wrong ``0xFC``.
    """
    if not frame or frame[tail_index] != FRAME_TAIL:
        return None
    body_bytes = frame[3:tail_index]
    body = unescape(body_bytes)
    rebuilt = frame[:3] + body + bytes((FRAME_TAIL,))
    if rebuilt[2] != len(rebuilt) - 4:
        return None
    return rebuilt


def _decode_escaped(frame: bytes) -> tuple[int, bytes] | None:
    """Decode a frame whose payload/checksum contains escaped bytes."""
    decoded = _unescape_frame(frame)
    return _decode_one(decoded) if decoded is not None else None


def _walk_frames(data: bytes) -> list[bytes]:
    """Cut *data* into frame candidates.

    The length byte counts unescaped bytes. Try the raw length first, then
    account for any escaped bytes if the raw candidate is invalid.
    """
    frames: list[bytes] = []
    index = 0
    length = len(data)
    while index < length - 1:
        if data[index] != FRAME_HEADER[0] or data[index + 1] != FRAME_HEADER[1]:
            index += 1
            continue
        if index + 3 > length:
            break
        # Total length in bytes; byte 0/1 = header, byte 2 = length.
        expected = data[index + 2] + 4
        # A raw FD 01 / FD 02 is data, not necessarily an escape. Prefer a
        # complete, valid raw frame before counting escape sequences.
        raw = data[index : index + expected]
        if len(raw) == expected and _decode_one(raw) is not None:
            frames.append(raw)
            index += expected
            continue
        cursor = index + 3
        # Bytes following the length byte: src, dst, cmd, payload, checksum.
        # The trailing 0xFC is part of the frame but needs no counting.
        for _ in range(expected - 4):
            if cursor >= length:
                break
            if (
                data[cursor] == FRAME_ESCAPE
                and cursor + 1 < length
                and data[cursor + 1] in (0x01, 0x02)
            ):
                cursor += 2
            else:
                cursor += 1
        if cursor >= length:
            break
        frames.append(data[index : cursor + 1])
        index = cursor + 1
    return frames


def decode_frame(data: bytes | bytearray) -> tuple[int, bytes] | None:
    """Return ``(cmd, payload)`` of the first valid frame, or ``None``."""
    frames = decode_frames(data)
    return frames[0] if frames else None


def decode_frames(data: bytes | bytearray) -> list[tuple[int, bytes]]:
    """Decode every valid frame contained in *data*."""
    result: list[tuple[int, bytes]] = []
    for candidate in _walk_frames(bytes(data)):
        decoded = _decode_one(candidate) or _decode_escaped(candidate)
        if decoded is None:
            _LOGGER.debug("Discarding invalid frame: %s", candidate.hex(" "))
            continue
        result.append(decoded)
    return result


def build_query(cmd: int, dst: int = ADDR_TOILET) -> bytes:
    """Build a 12 byte state query frame (as sent by ``quaryDeviceState``).

    Layout: ``F3 F4 08 92 dst cmd 00 00 00 00 chk FC`` — four zero payload
    bytes, so the total length is always 12.
    """
    return encode_frame(cmd, bytes(4), dst=dst)
