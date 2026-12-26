"""Toilet bit parsing tests (no Home Assistant required)."""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from custom_components.jomoo.const import FILTER_LIFETIME_MINUTES
from custom_components.jomoo.model import DeviceProfile, ToiletState
from custom_components.jomoo.protocol.frame import decode_frame
from custom_components.jomoo.protocol.toilet import (
    ToiletProtocol,
    apply_notification,
    build_bubble_frame,
    build_full_param_frame,
    build_sub_action,
    clean_mode_name,
    parse_notification,
)


def test_zd6350_query_and_actions():
    protocol = ToiletProtocol(DeviceProfile.from_type_code("237899"))
    query = bytes.fromhex("F3 F4 08 92 00 E2 00 00 00 00 7C FC")
    assert protocol.initial_frames() + protocol.poll_frames() == [query]
    state = ToiletState()
    protocol.apply(state, 0xE2, bytes.fromhex("3E 53 B2 24"))
    protocol.apply(state, 0xFA, bytes.fromhex("3E 53 B2 24 A1 00 00 31"))
    assert protocol.start_flush(large=True, state=state) == bytes.fromhex(
        "F3 F4 0F 92 21 0E 3E 53 B2 10 00 20 00 00 00 00 00 43 FC"
    )
    assert protocol.start_flush(large=False, state=state) == bytes.fromhex(
        "F3 F4 0F 92 21 0F 3E 53 B2 10 00 20 00 00 00 00 00 44 FC"
    )
    assert protocol.start_woman_wash(state)[5:9] == bytes.fromhex("0B 3E 43 A2")


def test_fa_optional_eighth_byte():
    short = parse_notification(0xFA, bytes(7))
    assert "foot_sensor" not in short
    assert "wide_wash_level" not in short
    assert "auto_small_flush" not in short
    full = parse_notification(0xFA, bytes(7) + b"\x33")
    assert full["foot_sensor"] == full["auto_small_flush"] == 1
    assert full["wide_wash_level"] == 3
    assert parse_notification(0xFA, bytes(8))["wide_wash_level"] == 1


def test_e2_parses_temperature_and_switches():
    # b6=0x57 -> water 5 (b7..b4), auto_cover 0 (b3), gesture 1 (b2),
    #             auto_flush 1 (b1), night light 1 (b0)
    # b7=0x2A -> nozzle 2, seat 10
    # b8=0x93 -> light_sensor 1, pressure 1, air 3
    payload = bytes((0x57, 0x2A, 0x93, 0x00))
    values = parse_notification(0xE2, payload)
    assert values["water_temp_level"] == 5
    assert values["auto_cover"] == 0
    assert values["gesture"] == 1
    assert values["auto_flush"] == 1
    assert values["night_light"] == 1
    assert values["hipwash_nozzle_position"] == 2
    assert values["seat_temp_level"] == 10
    assert values["light_sensor"] == 1
    assert values["hipwash_water_pressure"] == 1
    assert values["air_temp_level"] == 3


def test_e2_cover_ring_bits_are_inverted():
    profile = DeviceProfile.from_type_code("000000")
    # only models flagged useE2CoverRing consume the cover/ring bits
    profile.use_e2_cover_ring = True
    state = ToiletState()
    # bit7 = 0 -> cover open (1), bit3 = 1 -> ring closed (0)
    apply_notification(state, 0xE2, bytes((0x00, 0x00, 0x00, 0x08)), profile)
    assert state.ring_on == 0
    assert state.cover_on == 1


def test_c2_countdown_and_mode():
    # b8=0x2C b9=0x01 -> 300 s, b10=0x65 -> clean mode 5
    values = parse_notification(0xC2, bytes((0x00, 0x00, 0x2C, 0x01, 0x65)))
    assert values["remain_seconds"] == 300
    assert values["clean_mode_id"] == 5


def test_c2_rejects_out_of_range_countdown():
    # 601 s exceeds the 600 s cap and is ignored by the mini program
    values = parse_notification(0xC2, bytes((0x00, 0x00, 0x59, 0x02, 0x03)))
    assert "remain_seconds" not in values
    assert values["clean_mode_id"] == 3


def test_e7_filter_percentage():
    # 10 hours -> 600 minutes used
    values = parse_notification(0xE7, bytes((0x00, 0x00, 0x0A, 0x00)))
    assert values["filter_use_minutes"] == 600
    expected = 100 * (FILTER_LIFETIME_MINUTES - 600) / FILTER_LIFETIME_MINUTES
    assert values["filter_percent"] == round(expected * 10) / 10


def test_e7_filter_minutes_high_bits():
    # b8 = 0x00 with b9 bit7 set -> (0x00 & 0xC0) << 8 = 0, minutes = 0x3F
    values = parse_notification(0xE7, bytes((0x00, 0x00, 0x00, 0xBF)))
    assert values["filter_use_minutes"] == 63


def test_e9_seat_and_faults():
    payload = bytes((0x88, 0x80, 0x00, 0x00, 0x00))
    values = parse_notification(0xE9, payload)
    assert values["is_on_seat"] == 1
    assert values["cover_on_e9"] == 1
    assert values["water_shortage"] == 1
    assert values["deodorization"] == 0


def test_ea_cover_ring_state_and_run_flags():
    # b6 bit1 ring closed, bit3 cover closed, bit5 ring moving, bit6 cover moving
    values = parse_notification(0xEA, bytes((0b01101010,)))
    assert values["ring_on"] == 1
    assert values["cover_on"] == 1
    assert values["ring_run"] == 1
    assert values["cover_run"] == 1


def test_ea_cover_and_ring_are_not_confused_with_run_flags():
    # bit1/bit3 are the *state* bits; the old parser reported them as "running"
    values = parse_notification(0xEA, bytes((0b00001010,)))
    assert values["ring_on"] == 1
    assert values["cover_on"] == 1
    assert values["ring_run"] == 0
    assert values["cover_run"] == 0


def test_ea_sense_settings():
    # b8 = 0x2B -> sensitive 0, distance 11; b9 = 3 -> clamped to the 10 cm floor
    values = parse_notification(0xEA, bytes((0x00, 0x00, 0x2B, 0x03)))
    assert values["auto_cover_sensitive"] == 0
    assert values["flip_sense_distance"] == 11
    assert values["infinite_sense_distance"] == 10


def test_ea_short_payload_keeps_sense_fields_absent():
    # length guards: b8 needs 3 bytes, b9 needs 4
    values = parse_notification(0xEA, bytes((0x00,)))
    assert "flip_sense_distance" not in values
    assert "infinite_sense_distance" not in values


def test_ea_cover_state_ignored_when_e9_reports_it():
    profile = DeviceProfile.from_type_code("000000")
    profile.use_e9_cover = True
    state = ToiletState(cover_on=0)
    apply_notification(state, 0xEA, bytes((0b00001000,)), profile)
    assert state.cover_on == 0


def test_ea_cover_state_used_when_e9_is_unused():
    profile = DeviceProfile.from_type_code("000000")
    profile.use_e9_cover = False
    state = ToiletState(cover_on=0)
    apply_notification(state, 0xEA, bytes((0b00001000,)), profile)
    assert state.cover_on == 1


def test_fa_parameter_echo():
    # b6=0x12 -> auto_flush 1, auto_cover 0, water 1
    # b7=0x85 -> nozzle 0, seat 5
    # b8=0xA2 -> light_sensor 1, pressure 2, air 2
    # b9=0x33 -> woman nozzle 3, pressure 3; b10=0x31 -> wind speed 3, deodor 1
    payload = bytes((0x12, 0x85, 0xA2, 0x33, 0x31, 0x00, 0x04))
    values = parse_notification(0xFA, payload)
    assert values["auto_flush"] == 1
    assert values["auto_cover"] == 0
    assert values["water_temp_level"] == 1
    assert values["hipwash_nozzle_position"] == 0
    assert values["seat_temp_level"] == 5
    assert values["air_temp_level"] == 2
    assert values["hipwash_water_pressure"] == 2
    assert values["woman_nozzle_position"] == 3
    assert values["woman_water_pressure"] == 3
    assert values["wind_speed_level"] == 3
    assert values["auto_deodorization"] == 1


def test_fa_unblock_and_flush_flags():
    # b6 bit7 unblock; b10 bit1 close-cover-flush, bit2 small flush,
    # bit3 large flush, bits4-6 wind speed
    payload = bytes((0x80, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00))
    values = parse_notification(0xFA, payload)
    assert values["unblock_switch"] == 1
    assert values["auto_close_cover_with_flush"] == 0
    assert values["flush_small_switch"] == 0
    assert values["flush_large_switch"] == 0

    # 0x04 -> only the small flush bit, so the three flags stay distinguishable
    values = parse_notification(0xFA, bytes((0x00, 0x00, 0x00, 0x00, 0x04, 0x00, 0x00)))
    assert values["auto_close_cover_with_flush"] == 0
    assert values["flush_small_switch"] == 1
    assert values["flush_large_switch"] == 0

    # 0x0A -> close-cover-flush + large flush, small flush off
    values = parse_notification(0xFA, bytes((0x00, 0x00, 0x00, 0x00, 0x0A, 0x00, 0x00)))
    assert values["auto_close_cover_with_flush"] == 1
    assert values["flush_small_switch"] == 0
    assert values["flush_large_switch"] == 1


def test_fa_filter_life_alarm_enable():
    payload = bytes((0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01))
    assert parse_notification(0xFA, payload)["filter_life_alarm_enable"] == 1
    payload = bytes((0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00))
    assert parse_notification(0xFA, payload)["filter_life_alarm_enable"] == 0


def test_full_param_frame_bits():
    state = ToiletState(
        water_temp_level=3,
        seat_temp_level=5,
        air_temp_level=2,
        wind_speed_level=4,
        hipwash_nozzle_position=2,
        hipwash_water_pressure=1,
        auto_flush=1,
        auto_cover=1,
        gesture=0,
        night_light=1,
    )
    cmd, payload = decode_frame(build_full_param_frame(state))
    assert cmd == 0x19
    assert len(payload) == 11
    assert payload[0] == 0x3B  # 3<<4 | 1<<3 | 0<<2 | 1<<1 | 1
    assert payload[1] == 0x25  # 2<<4 | 5
    assert payload[2] == 0x12  # 1<<4 | 2
    assert payload[5] == 0x40  # wind speed 4 << 4


def test_full_param_frame_roundtrip_through_parser():
    state = ToiletState(
        water_temp_level=2,
        seat_temp_level=3,
        air_temp_level=1,
        wind_speed_level=3,
        hipwash_nozzle_position=4,
        hipwash_water_pressure=2,
        auto_flush=1,
        auto_cover=0,
        gesture=1,
        night_light=0,
    )
    _cmd, payload = decode_frame(build_full_param_frame(state))
    values = parse_notification(0xFA, payload[:7])
    assert values["auto_flush"] == 1
    assert values["auto_cover"] == 0
    assert values["water_temp_level"] == 2
    assert values["hipwash_nozzle_position"] == 4
    assert values["seat_temp_level"] == 3
    assert values["hipwash_water_pressure"] == 2
    assert values["air_temp_level"] == 1


def test_sub_action_frame():
    assert decode_frame(build_sub_action(0x20, 1)) == (0x1F, bytes((0x20, 0x01)))
    assert decode_frame(build_bubble_frame()) == (0x1F, bytes((0x20, 0x01)))


def test_optimistic_values_cleared_by_device_report():
    state = ToiletState()
    state.set_optimistic("seat_temp_level", 4)
    assert state.seat_temp_level == 4
    state.apply({"seat_temp_level": 2})
    assert state.seat_temp_level == 2
    assert "seat_temp_level" not in state.optimistic


def test_clean_mode_name():
    assert clean_mode_name(101) == "hip_wash"
    assert clean_mode_name(102) == "woman_wash"
    assert clean_mode_name(None) is None


def test_profile_lookup_falls_back_to_default():
    profile = DeviceProfile.from_type_code("ffffff")
    assert profile.type_code == "ffffff"
    assert profile.max_wind_temp_level >= 1
