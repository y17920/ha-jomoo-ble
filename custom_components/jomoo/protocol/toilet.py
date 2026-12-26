"""Toilet semantics for the 0xF3F4 protocol.

Every bit manipulation below mirrors ``src/utils/bluetooth/toilet/ToiletController.js``;
the line references in the comments point at the originating code so the
parsing can be re-verified against the mini program when a new model appears.
"""

from __future__ import annotations

from typing import Any

from ..const import (
    ADDR_BROADCAST,
    CMD_ACTION,
    CMD_COVER_CLOSE,
    CMD_COVER_OPEN,
    CMD_DEODORIZATION,
    CMD_DRY,
    CMD_FLUSH_LARGE,
    CMD_FLUSH_SMALL,
    CMD_HIP_WASH,
    CMD_PARAM_FAST,
    CMD_PARAM_FULL,
    CMD_QUERY_ACTIVE,
    CMD_QUERY_COUNTDOWN,
    CMD_QUERY_COVER,
    CMD_QUERY_FILTER,
    CMD_QUERY_PARAMS,
    CMD_QUERY_SEAT,
    CMD_QUERY_STATE,
    CMD_RING_OPEN,
    CMD_STOP,
    CMD_WOMAN_WASH,
    FILTER_LIFETIME_MINUTES,
    SUB_BUBBLE,
)
from ..model import ToiletState
from .frame import build_query, encode_frame

CLEAN_MODE_NAMES = {
    0: None,
    101: "hip_wash",
    102: "woman_wash",
    103: "dry",
    104: "enema_wash",
    105: "auto_hip_wash",
    106: "auto_woman_wash",
    107: "nozzle_clean",
    108: "replace_nozzle",
    109: "comfort_bath",
    110: "red_blue_light",
    111: "soft_mist_wash",
    # running state derived from E9 (not part of CleanMode enum)
    1: "standby",
}

# E9 work state byte (ToiletController.js dealWithE9, e[9]).
_E9_WORK_MODE = {
    0x01: "idle",
    0x02: "idle",
    0x03: "nozzle_clean",
    0x83: "replace_nozzle",
    0x10: "dry",
    0x90: "dry",
}

_PARAM_KEYS = (
    "water_temp_level",
    "seat_temp_level",
    "air_temp_level",
    "wind_speed_level",
    "hipwash_nozzle_position",
    "woman_nozzle_position",
    "hipwash_water_pressure",
    "woman_water_pressure",
    "wide_wash_level",
    "auto_flush",
    "auto_cover",
    "gesture",
    "night_light",
    "light_sensor",
    "smart_power_save",
    "auto_deodorization",
    "auto_bubble",
    "season_temp",
    "uv_disinfect",
    "atmosphere_light",
    "atmosphere_light_mode",
    "self_clean",
)


def _get(state: ToiletState, key: str, default: int = 0) -> int:
    value = getattr(state, key)
    return default if value is None else int(value)


def _full_param_payload(state: ToiletState) -> bytes:
    """Return the 11 parameter bytes carried by action / 0x19 frames."""
    byte6 = (
        (_get(state, "water_temp_level") << 4)
        | (_get(state, "auto_cover") << 3)
        | (_get(state, "gesture") << 2)
        | (_get(state, "auto_flush") << 1)
        | _get(state, "night_light")
    )
    # The nozzle position slot is shared: the app sends the hip wash position
    # for plain parameter frames (woman position reuses the same nibble).
    byte7 = (
        (_get(state, "smart_power_save") << 7)
        | (_get(state, "hipwash_nozzle_position") << 4)
        | _get(state, "seat_temp_level")
    )
    byte8 = (
        (_get(state, "light_sensor") << 7)
        | (_get(state, "hipwash_water_pressure") << 4)
        | _get(state, "air_temp_level")
    )
    byte9 = _get(state, "wide_wash_level") << 4
    byte10 = 0
    byte11 = _get(state, "wind_speed_level") << 4
    byte12 = 0
    byte13 = 0
    byte14 = 0
    byte15 = 0
    byte16 = 0  # cleanModeId | userId<<4
    return bytes(
        (
            byte6,
            byte7,
            byte8,
            byte9,
            byte10,
            byte11,
            byte12,
            byte13,
            byte14,
            byte15,
            byte16,
        )
    )


def build_full_param_frame(state: ToiletState, cmd: int = CMD_PARAM_FULL) -> bytes:
    """Build the 19 byte ``cmd 0x19`` frame that carries the whole config.

    See ``_startToiletFunction`` / ``createStartCustomWashCmd`` in the mini
    program; the frame always carries the full parameter block.
    """
    return encode_frame(cmd, _full_param_payload(state))


def build_param_frame(
    state: ToiletState,
    *,
    woman: bool = False,
    air_mode: bool = False,
    cmd: int = CMD_PARAM_FULL,
) -> bytes:
    """Build a frame for the same 0x19 command.

    ``woman`` selects the woman nozzle position / water pressure nibbles and
    ``air_mode`` puts the wind speed into the pressure nibble, exactly like
    ``_startToiletFunction`` does for dry related commands.
    """
    byte6 = (
        (_get(state, "water_temp_level") << 4)
        | (_get(state, "auto_cover") << 3)
        | (_get(state, "gesture") << 2)
        | (_get(state, "auto_flush") << 1)
        | _get(state, "night_light")
    )
    nozzle = (
        _get(state, "woman_nozzle_position") if woman else _get(state, "hipwash_nozzle_position")
    )
    byte7 = (_get(state, "smart_power_save") << 7) | (nozzle << 4) | _get(state, "seat_temp_level")
    if air_mode and _get(state, "wind_speed_level"):
        pressure = _get(state, "wind_speed_level")
    else:
        pressure = (
            _get(state, "woman_water_pressure") if woman else _get(state, "hipwash_water_pressure")
        )
    byte8 = (_get(state, "light_sensor") << 7) | (pressure << 4) | _get(state, "air_temp_level")
    payload = bytes(
        (
            byte6,
            byte7,
            byte8,
            _get(state, "wide_wash_level") << 4,
            0,
            _get(state, "wind_speed_level") << 4,
            0,
            0,
            0,
            0,
            0,
        )
    )
    return encode_frame(cmd, payload)


def build_fast_param_frame(state: ToiletState, *, woman: bool = False) -> bytes:
    """Build a ``cmd 0x18`` frame (pressure/position only, 11 bytes total)."""
    nozzle = (
        _get(state, "woman_nozzle_position") if woman else _get(state, "hipwash_nozzle_position")
    )
    pressure = (
        _get(state, "woman_water_pressure") if woman else _get(state, "hipwash_water_pressure")
    )
    payload = bytes((_get(state, "seat_temp_level"), (nozzle << 4) | 0, pressure))
    return encode_frame(CMD_PARAM_FAST, payload)


def build_action(cmd: int, *, state: ToiletState | None = None, woman: bool = False) -> bytes:
    """Build a clean/dry/cover action frame (same layout as ``cmd 0x19``).

    ``_startToiletFunction`` in the mini program always fills the current
    settings into bytes 6..16 and only swaps the command byte; sending zeros
    instead would reset every parameter on the toilet.
    """
    if state is None:
        return encode_frame(cmd, bytes(11))
    if woman:
        return build_param_frame(state, woman=True, cmd=cmd)
    return encode_frame(cmd, _full_param_payload(state))


def build_sub_action(sub: int, value: int = 1) -> bytes:
    """Build a ``cmd 0x1F`` sub-action frame (bubbling, massage, unblock ...)."""
    return encode_frame(CMD_ACTION, bytes((sub, value)))


def build_bubble_frame() -> bytes:
    """Start the foam shield (``startBubble`` in the mini program)."""
    return encode_frame(CMD_ACTION, bytes((SUB_BUBBLE, 1)))


def build_queries() -> list[bytes]:
    """Return the queries sent right after connecting.

    The mini program's ``onDeviceReady`` only calls ``quaryDeviceState()``
    (``0xE2`` broadcast, 12 bytes); the toilet answers with the E2 / E9 / FA /
    E7 / EA reports that fill the whole state model.
    """
    return [build_query(CMD_QUERY_STATE, dst=ADDR_BROADCAST)]


def build_poll_queries() -> list[bytes]:
    """Return the lighter queries used for the periodic poll."""
    return [build_query(CMD_QUERY_STATE, dst=ADDR_BROADCAST)]


def _parse_e2(payload: bytes) -> dict[str, Any]:
    """``dealWithE2`` — 0xE2 peripheral state."""
    if len(payload) < 2:
        return {}
    b6, b7 = payload[0], payload[1]
    values: dict[str, Any] = {
        "water_temp_level": (b6 >> 4) & 0x07,
        "auto_cover": (b6 >> 3) & 0x01,
        "gesture": (b6 >> 2) & 0x01,
        "auto_flush": (b6 >> 1) & 0x01,
        "night_light": b6 & 0x01,
        "hipwash_nozzle_position": (b7 >> 4) & 0x07,
        "seat_temp_level": b7 & 0x0F,
    }
    if len(payload) >= 3:
        b8 = payload[2]
        values.update(
            {
                "light_sensor": (b8 >> 7) & 0x01,
                "hipwash_water_pressure": (b8 >> 4) & 0x07,
                "air_temp_level": b8 & 0x07,
            }
        )
    if len(payload) >= 4:
        b9 = payload[3]
        values.update(
            {
                "woman_water_pressure": (b9 >> 4) & 0x07,
                "woman_nozzle_position": b9 & 0x07,
            }
        )
        # Only models flagged with useE2CoverRing report cover/ring here, and
        # the bits are inverted (0 = open).
        values["_cover_ring_available"] = True
        values["cover_on_e2"] = 0 if (b9 >> 7) & 0x01 else 1
        values["ring_on_e2"] = 0 if (b9 >> 3) & 0x01 else 1
    return values


def _parse_c2(payload: bytes) -> dict[str, Any]:
    """``dealWithC2`` — 0xC2 wash/dry countdown."""
    if len(payload) < 5:
        return {}
    seconds = payload[2] + 256 * payload[3]
    mode_byte = payload[4]
    values: dict[str, Any] = {
        "clean_mode_id": mode_byte & 0x0F,
    }
    if 0 < seconds <= 600:
        values["remain_seconds"] = seconds
    elif seconds == 0:
        values["remain_seconds"] = 0
    return values


def _parse_e7(payload: bytes) -> dict[str, Any]:
    """``dealWithE7`` — 0xE7 filter life."""
    if len(payload) < 4:
        return {}
    high, minutes_nibble = payload[2], payload[3]
    hours = (((high & 0xC0) >> 6) << 8) | high
    minutes = 60 * hours + (minutes_nibble & 0x3F)
    percent = (100 * (FILTER_LIFETIME_MINUTES - minutes)) / FILTER_LIFETIME_MINUTES
    percent = max(0.0, min(100.0, round(percent * 10) / 10))
    return {"filter_use_minutes": minutes, "filter_percent": percent}


def _parse_ed(payload: bytes) -> dict[str, Any]:
    """``dealWithED`` — activation state."""
    if len(payload) < 2:
        return {}
    return {"is_active": 1 if payload[1] == 1 else 0}


def _parse_e9(payload: bytes) -> dict[str, Any]:
    """``dealWithE9`` — 0xE9 seat / fault / work state."""
    if len(payload) < 3:
        return {}
    b6, b7, b8 = payload[0], payload[1], payload[2]
    values: dict[str, Any] = {
        "deodorization": (b6 >> 5) & 0x01,
        "is_on_seat": (b6 >> 7) & 0x01,
        "cover_on_e9": (b6 >> 3) & 0x01,
        "inlet_sensor_fault": b7 & 0x01,
        "outlet_sensor_fault": (b7 >> 2) & 0x01,
        "inlet_over_temperature": (b7 >> 4) & 0x01,
        "outlet_over_temperature": (b7 >> 5) & 0x01,
        "flow_abnormal": 1 if ((b7 >> 6) & 0x01) or ((b7 >> 3) & 0x01) else 0,
        "water_shortage": (b7 >> 7) & 0x01,
        "seat_temp_error": (b8 >> 1) & 0x01,
        "seat_temp_over": (b8 >> 5) & 0x01,
        "ambient_sensor_fault": b8 & 0x01,
    }
    if len(payload) >= 5:
        work = payload[3]
        mode_flags = payload[4]
        values["is_massage_wash"] = (mode_flags >> 7) & 0x01
        mode = _E9_WORK_MODE.get(work)
        if mode is None and mode_flags & 0xFC:
            if mode_flags & 0x20:
                mode = "hip_wash"
            elif mode_flags & 0x40:
                mode = "woman_wash"
        if mode is None:
            mode = "idle"
    if len(payload) >= 8:
        values["is_drying"] = 1 if payload[5] == 0x90 else 0
    return values


def _parse_ea(payload: bytes) -> dict[str, Any]:
    """``dealWithEA`` — cover / ring state plus the auto flip settings.

    Bit layout of ``e[6]``: bit1 ring closed, bit3 cover closed, bit5 ring
    moving, bit6 cover moving.  ``e[8]`` carries the flip sensitivity (bit4)
    and the sense distance (low nibble); ``e[9]`` the stepless distance.
    """
    values: dict[str, Any] = {}
    if payload:
        b6 = payload[0]
        values["ring_on"] = (b6 >> 1) & 0x01
        values["cover_on"] = (b6 >> 3) & 0x01
        values["ring_run"] = (b6 >> 5) & 0x01
        values["cover_run"] = (b6 >> 6) & 0x01
    if len(payload) >= 3:
        b8 = payload[2]
        values["auto_cover_sensitive"] = (b8 >> 4) & 0x01
        values["flip_sense_distance"] = b8 & 0x0F
    if len(payload) >= 4:
        # The device clamps anything below 10 cm up to the 10 cm minimum.
        values["infinite_sense_distance"] = max(payload[3], 10)
    return values


def _parse_fa(payload: bytes) -> dict[str, Any]:
    """``dealWithFA`` — 0xFA full parameter echo."""
    if len(payload) < 7:
        return {}
    b6, b7, b8, b9, b10, b11, b12 = payload[0:7]
    values: dict[str, Any] = {
        "unblock_switch": (b6 >> 7) & 0x01,
        "auto_flush": (b6 >> 1) & 0x01,
        "auto_cover": (b6 >> 3) & 0x01,
        "water_temp_level": (b6 >> 4) & 0x07,
        "hipwash_nozzle_position": (b7 >> 4) & 0x07,
        "smart_power_save": (b7 >> 7) & 0x01,
        "seat_temp_level": b7 & 0x07,
        "light_sensor": (b8 >> 7) & 0x01,
        "hipwash_water_pressure": (b8 >> 4) & 0x07,
        "air_temp_level": b8 & 0x07,
        "woman_nozzle_position": b9 & 0x0F,
        "woman_water_pressure": (b9 >> 4) & 0x0F,
        "auto_deodorization": b10 & 0x01,
        "auto_close_cover_with_flush": (b10 >> 1) & 0x01,
        "flush_small_switch": (b10 >> 2) & 0x01,
        "flush_large_switch": (b10 >> 3) & 0x01,
        "wind_speed_level": (b10 & 0x70) >> 4,
        "season_temp": (b11 >> 3) & 0x01,
        "atmosphere_light": (b11 >> 4) & 0x01,
        "uv_disinfect": (b11 >> 5) & 0x01,
        "atmosphere_light_mode": (b11 >> 6) & 0x03,
        "filter_life_alarm_enable": b12 & 0x01,
        "filter_insufficient": (b12 >> 1) & 0x01,
        "auto_bubble": (b12 >> 3) & 0x01,
    }
    if len(payload) >= 8:
        # e[13]: bit5 foot sensor, bit4 auto small flush, bits 0-2 wide wash.
        b13 = payload[7]
        values.update(
            {
                "foot_sensor": (b13 >> 5) & 0x01,
                "auto_small_flush": (b13 >> 4) & 0x01,
                "wide_wash_level": max(b13 & 0x07, 1),
            }
        )
    return values


_PARSERS = {
    CMD_QUERY_STATE: _parse_e2,
    CMD_QUERY_COUNTDOWN: _parse_c2,
    CMD_QUERY_FILTER: _parse_e7,
    CMD_QUERY_ACTIVE: _parse_ed,
    CMD_QUERY_SEAT: _parse_e9,
    CMD_QUERY_COVER: _parse_ea,
    CMD_QUERY_PARAMS: _parse_fa,
}


def parse_notification(cmd: int, payload: bytes) -> dict[str, Any]:
    """Parse a notification payload for *cmd* into state field values."""
    parser = _PARSERS.get(cmd)
    return {} if parser is None else parser(payload)


def apply_notification(state: ToiletState, cmd: int, payload: bytes, profile) -> str:
    """Merge a notification into *state* and return the payload kind handled."""
    values = parse_notification(cmd, payload)
    cover_e2 = values.pop("_cover_ring_available", False)
    cover_e2_on = values.pop("cover_on_e2", None)
    ring_e2_on = values.pop("ring_on_e2", None)
    cover_e9_on = values.pop("cover_on_e9", None)
    e9_drying = values.pop("is_drying", None)
    ea_cover = values.pop("cover_on", None) if cmd == CMD_QUERY_COVER else None
    ea_ring = values.pop("ring_on", None) if cmd == CMD_QUERY_COVER else None

    if e9_drying is not None:
        values["is_drying"] = e9_drying
    state.apply(values)

    if cover_e2 and profile.use_e2_cover_ring:
        if cover_e2_on is not None:
            state.cover_on = cover_e2_on
            state.optimistic.pop("cover_on", None)
        if ring_e2_on is not None:
            state.ring_on = ring_e2_on
            state.optimistic.pop("ring_on", None)
    if cover_e9_on is not None and profile.use_e9_cover:
        state.cover_on = cover_e9_on
        state.optimistic.pop("cover_on", None)
    # 0xEA only carries the cover/ring state on models that do not report it
    # through 0xE9 or 0xE2, otherwise the two sources would fight each other.
    if ea_cover is not None and not profile.use_e9_cover:
        state.cover_on = ea_cover
        state.optimistic.pop("cover_on", None)
    if ea_ring is not None and not profile.use_e2_cover_ring:
        state.ring_on = ea_ring
        state.optimistic.pop("ring_on", None)

    return f"{cmd:#04x}"


def clean_mode_name(mode: int | None) -> str | None:
    """Translation key for a ``CleanMode`` id.

    The returned key is looked up in ``entity.sensor.mode.state`` so the UI can
    localise it; it is intentionally ASCII to satisfy hassfest's key rules.
    """
    if mode is None:
        return None
    return CLEAN_MODE_NAMES.get(mode, f"mode_{mode}")


def param_keys() -> tuple[str, ...]:
    """Fields carried by a full parameter frame."""
    return _PARAM_KEYS


class ToiletProtocol:
    """Handler binding the toilet frame builders to a device profile."""

    def __init__(self, profile) -> None:
        self.profile = profile

    def poll_frames(self) -> list[bytes]:
        frames = build_poll_queries()
        if self.profile.type_code != "237899":
            frames.append(build_query(CMD_QUERY_SEAT))
        return frames

    def initial_frames(self) -> list[bytes]:
        # The coordinator also sends poll_frames on connect. ZD6350 reports
        # all parameters in response to E2; keep extra queries on other models.
        if self.profile.type_code == "237899":
            return []
        return [build_query(CMD_QUERY_PARAMS), build_query(CMD_QUERY_FILTER)]

    def apply(self, state: ToiletState, cmd: int, payload: bytes) -> str | None:
        return apply_notification(state, cmd, payload, self.profile)

    # --- action builders (shared surface with the 0xFC handlers) ---------
    def build(self, cmd: int, payload: bytes = b"", user: int = 0x00) -> bytes:
        """Build a bare 0xF3F4 frame for *cmd*."""
        return encode_frame(cmd, payload)

    def start_flush(self, large: bool = True, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_FLUSH_LARGE if large else CMD_FLUSH_SMALL, state=state)

    def start_self_clean(self, state: ToiletState | None = None) -> bytes:
        """The 0xF3F4 firmware has no standalone self clean command."""
        return build_action(CMD_FLUSH_LARGE, state=state)

    def stop_self_clean(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_STOP, state=state)

    def close_cover(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_COVER_CLOSE, state=state)

    def close_ring(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_STOP, state=state)

    def start_hip_wash(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_HIP_WASH, state=state)

    def start_woman_wash(self, state: ToiletState | None = None) -> bytes:
        # _startToiletFunction(11) sets woman=True: woman nozzle/water pressure.
        return build_action(CMD_WOMAN_WASH, state=state, woman=True)

    def start_dry(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_DRY, state=state)

    def stop_clean(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_STOP, state=state)

    def start_cover(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_COVER_OPEN, state=state)

    def start_ring(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_RING_OPEN, state=state)

    def bubble_frame(self) -> bytes:
        return build_bubble_frame()

    def deodorize(self, state: ToiletState | None = None) -> bytes:
        return build_action(CMD_DEODORIZATION, state=state)

    def sub_action_frame(self, sub: int, value: int = 1) -> bytes:
        return build_sub_action(sub, value)

    def param_frame(self, state: ToiletState) -> bytes:
        return build_full_param_frame(state)


__all__ = [
    "apply_notification",
    "build_action",
    "build_bubble_frame",
    "build_fast_param_frame",
    "build_full_param_frame",
    "build_param_frame",
    "build_poll_queries",
    "build_queries",
    "build_sub_action",
    "clean_mode_name",
    "parse_notification",
]
