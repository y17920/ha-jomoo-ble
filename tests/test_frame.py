"""Frame codec tests (no Home Assistant required)."""

from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from custom_components.jomoo.protocol.frame import (
    FrameError,
    build_query,
    checksum,
    decode_frame,
    decode_frames,
    encode_frame,
    escape,
    unescape,
)


def test_encode_frame_layout():
    frame = encode_frame(0x0E, escaped=False)
    # F3 F4 len src dst cmd chk FC  -> 8 bytes, len = 8 - 4
    assert frame[0:2] == b"\xf3\xf4"
    assert frame[2] == len(frame) - 4 == 4
    assert frame[3] == 146
    assert frame[4] == 33
    assert frame[5] == 0x0E
    assert frame[-1] == 0xFC
    assert frame[-2] == checksum(frame[2:-2])


def test_checksum_matches_source_algorithm():
    body = bytes((0x0C, 0x92, 0x21, 0xE2, 0x00, 0x00, 0x00, 0x00))
    assert checksum(body) == sum(body) & 0xFF


def test_roundtrip_unescaped():
    frame = encode_frame(0x19, bytes(range(11)), escaped=False)
    assert decode_frame(frame) == (0x19, bytes(range(11)))


def test_roundtrip_escaped():
    # payload containing 0xFC and 0xFD exercises the escape path
    payload = bytes((0xFC, 0xFD, 0x00, 0xFC))
    frame = encode_frame(0x1F, payload, escaped=True)
    assert frame[-1] == 0xFC
    assert b"\xfd\x01" in frame
    assert decode_frame(frame) == (0x1F, payload)


def test_escape_unescape_inverse():
    payload = bytes((0x00, 0xFC, 0xFD, 0xFF))
    assert unescape(escape(payload)) == payload


def test_invalid_checksum_is_dropped():
    frame = bytearray(encode_frame(0x0E, escaped=False))
    frame[-2] ^= 0xFF
    assert decode_frame(bytes(frame)) is None


def test_merged_notifications():
    first = encode_frame(0xE2, bytes((0x10, 0x00, 0x00, 0x00)))
    second = encode_frame(0xE9, bytes((0x00, 0x00, 0x00)))
    assert decode_frames(first + second) == [
        (0xE2, bytes((0x10, 0x00, 0x00, 0x00))),
        (0xE9, bytes((0x00, 0x00, 0x00))),
    ]


def test_build_query_is_twelve_bytes():
    frame = build_query(0xE2, dst=0)
    # An escaped tail and a missing zero also produced 12 bytes.
    assert frame == bytes.fromhex("F3 F4 08 92 00 E2 00 00 00 00 7C FC")
    assert decode_frame(frame) == (0xE2, bytes(4))


def test_raw_escape_sequence_does_not_consume_next_frame():
    payload = bytes.fromhex("FC FD 01 FD 02")
    raw = encode_frame(0xFA, payload)
    assert raw[6:-2] == payload
    assert decode_frames(raw + build_query(0xE2, dst=0)) == [(0xFA, payload), (0xE2, bytes(4))]


def test_invalid_command_rejected():
    with pytest.raises(FrameError):
        encode_frame(0x1FF)
