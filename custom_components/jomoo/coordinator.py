"""Coordinator for JOMOO toilets.

The toilet only accepts one BLE central at a time, so the integration never
keeps the link open on its own: it connects when an entity is used, releases the
link after :data:`DEFAULT_IDLE_DISCONNECT` seconds without traffic, and relies on
the device notifications for state updates (no polling).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .ble_client import JomooBleClient, JomooConnectionError
from .const import (
    CMD_DEODORIZATION,
    CMD_PARAM_FULL,
    CMD_QUERY_PARAMS,
    CMD_QUERY_STATE,
    CMD_STOP,
    CONF_CONNECT_TIMEOUT,
    CONF_IDLE_DISCONNECT,
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_IDLE_DISCONNECT,
    DOMAIN,
    PROTOCOL_XIAOMU,
)
from .model import DeviceProfile, ToiletState
from .protocol import get_handler, protocol_id
from .protocol.fc_frame import decode_fc_frames
from .protocol.frame import decode_frames
from .protocol.toilet import (
    build_action,
    build_full_param_frame,
    build_param_frame,
    build_sub_action,
    clean_mode_name,
)

_LOGGER = logging.getLogger(__name__)

FRAME_GAP = 0.08
# How long a "refresh state" request waits for the device to answer.
REFRESH_TIMEOUT = 2.0

# Numeric state field -> (0xFC handler setter, extra leading args ...)
_LEVEL_SETTERS: dict[str, tuple[str, ...]] = {
    "seat_temp_level": ("set_seat_temp",),
    "water_temp_level": ("set_water_temp",),
    "wind_speed_level": ("set_wind_speed",),
    "hipwash_water_pressure": ("set_nozzle_pressure", 0),
    "woman_water_pressure": ("set_nozzle_pressure", 1),
    "hipwash_nozzle_position": ("set_nozzle_position", 0),
    "woman_nozzle_position": ("set_nozzle_position", 1),
}

# Boolean state field -> 0xFC protocol handler setter.  Used for the switches
# that have no dedicated sub action.
_PARAM_SETTERS: dict[str, str] = {
    "auto_flush": "set_auto_flush",
    "auto_cover": "set_auto_cover",
    "night_light": "set_night_light",
    "light_sensor": "set_light_sensor",
    "smart_power_save": "set_smart_power_save",
    "auto_bubble": "set_auto_bubble",
    "auto_deodorization": "set_auto_deodorization",
    "uv_disinfect": "set_uv_water_disinfect",
    "season_temp": "set_auto_temp",
    "atmosphere_light": "set_atmosphere_light",
}

# --- 0xF3F4 (bleProtocol 0) write routing ----------------------------------
# The mini program sends every setting as the same 19 byte frame (full
# parameter block) and lets the command byte select which setting is written.
_XIAOMU_WOMAN_KEYS: frozenset[str] = frozenset({"woman_nozzle_position", "woman_water_pressure"})
_XIAOMU_CMD_KEYS: dict[str, int] = {
    "auto_deodorization": CMD_DEODORIZATION,  # setAutoDeodorization -> (18)
    "season_temp": 0x02,  # setAutoTemp -> (2)
}
# state key -> (sub command, value when on, value when off)
_XIAOMU_SUB_KEYS: dict[str, tuple[int, int, int]] = {
    "auto_bubble": (0x20, 0x02, 0x04),  # _setAutoBubbleAction
    "uv_disinfect": (0x21, 0x40, 0x20),  # setAutoUvWaterDisinfect
    "atmosphere_light": (0x33, 0x20, 0x10),  # setAtmosphereLight
    "auto_close_cover_with_flush": (0x25, 0x01, 0x02),  # setAutoCloseCoverWithFlush
    "auto_small_flush": (0x25, 0x04, 0x08),  # setAutoSmallFlush
    "foot_sensor": (0x24, 0x01, 0x02),  # setAutoFootSensor
}


class JomooCoordinator(DataUpdateCoordinator[ToiletState]):
    """Own the BLE client and keep :class:`ToiletState` in sync."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        address: str,
        profile: DeviceProfile,
    ) -> None:
        connect_timeout = entry.options.get(
            CONF_CONNECT_TIMEOUT,
            entry.data.get(CONF_CONNECT_TIMEOUT, DEFAULT_CONNECT_TIMEOUT),
        )
        idle = entry.options.get(
            CONF_IDLE_DISCONNECT,
            entry.data.get(CONF_IDLE_DISCONNECT, DEFAULT_IDLE_DISCONNECT),
        )
        # No periodic updates: ``update_interval=None`` plus an on-demand link.
        # A stale ``poll_interval`` in old entries is simply ignored.
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {address}",
            update_interval=None,
        )
        self.entry = entry
        self.address = format_mac(address)
        self.profile = profile
        self.protocol_id = protocol_id(profile)
        self.protocol = get_handler(profile)
        if hasattr(self.protocol, "address"):
            self.protocol.address = self.address
        self.data = ToiletState()
        self.available = False
        self.idle_timeout = max(float(idle), 0.0)
        self.last_activity: float | None = None
        self._pending: asyncio.Task | None = None
        self._last_seen_event: asyncio.Event = asyncio.Event()
        self._params_ready = asyncio.Event()
        self._param_reports: set[int] = set()
        self._idle_handle: asyncio.TimerHandle | None = None
        self._releasing = False
        self._link_listeners: list[CALLBACK_TYPE] = []
        self.client = JomooBleClient(
            hass,
            self.address,
            self._async_handle_notification,
            self._async_handle_disconnect,
            connect_timeout=float(connect_timeout),
        )

    # --- coordinator API ------------------------------------------------
    async def async_setup(self) -> None:
        """Register the reconnect callback without opening a connection.

        The link is opened on the first user action (or the "connect" button)
        so that the toilet stays free for the phone app while HA idles.
        """
        self.client.async_register_reconnect()

    async def async_shutdown(self) -> None:
        """Release the connection and callbacks."""
        self._async_cancel_idle()
        if self._pending is not None and not self._pending.done():
            self._pending.cancel()
        self.client.async_unregister_reconnect()
        await self.client.async_disconnect()
        self.available = False
        await super().async_shutdown()

    async def async_update_data(self) -> ToiletState:
        """Return the cached state; the device pushes its state on its own."""
        return self.data

    @property
    def connected(self) -> bool:
        """Return True while the GATT link is up."""
        return self.client.connected

    async def async_connect(self) -> bool:
        """Open the link on demand and request a first state report."""
        if self.client.connected:
            self._async_schedule_idle()
            return True
        try:
            await self.client.async_connect()
        except JomooConnectionError as err:
            self.available = False
            _LOGGER.debug("Cannot connect to %s: %s", self.address, err)
            self.async_set_update_error(UpdateFailed(f"cannot connect to {self.address}: {err}"))
            return False
        self._async_mark_connected()
        return True

    async def async_disconnect(self) -> None:
        """Drop the link immediately, freeing it for the phone app."""
        self._async_cancel_idle()
        self._releasing = True
        try:
            await self.client.async_disconnect()
        finally:
            self._releasing = False
        self._async_mark_disconnected(expected=True)

    async def async_refresh_state(self) -> bool:
        """Send the query frames and wait up to 2 s for a device report."""
        if not await self.async_connect():
            return False
        self._last_seen_event.clear()
        for frame in self.protocol.poll_frames():
            await self.async_send_raw(frame)
            await asyncio.sleep(FRAME_GAP)
        self._async_touch()
        try:
            await asyncio.wait_for(self._last_seen_event.wait(), REFRESH_TIMEOUT)
        except TimeoutError:
            _LOGGER.debug("No state report from %s within %.0fs", self.address, REFRESH_TIMEOUT)
            return False
        return True

    @callback
    def async_add_link_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Notify *listener* whenever the link goes up or down."""
        if listener not in self._link_listeners:
            self._link_listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._link_listeners:
                self._link_listeners.remove(listener)

        return _remove

    @callback
    def _async_notify_link(self) -> None:
        for listener in list(self._link_listeners):
            listener()

    # --- connection helpers ---------------------------------------------
    @callback
    def _async_mark_connected(self) -> None:
        self.available = True
        self._async_touch()
        self._async_notify_link()
        # Same as the mini program's onDeviceReady(): the handshake frames are
        # sent first, then a full state query right after the link comes up.
        self._async_schedule_refresh(0.0, initial=True)

    @callback
    def _async_mark_disconnected(self, *, expected: bool = False) -> None:
        was_available = self.available
        self._param_reports.clear()
        self._params_ready.clear()
        self.available = False
        self.last_activity = None
        if was_available:
            if expected:
                # A deliberate release (idle timer or "disconnect" button) is
                # not an error: read-only entities still go unavailable, but
                # no update failure is logged.
                self.async_update_listeners()
            else:
                self.async_set_update_error(UpdateFailed("device disconnected"))
        self._async_notify_link()

    @callback
    def _async_touch(self) -> None:
        """Reset the idle timer after any traffic."""
        self.last_activity = time.time()
        self._async_schedule_idle()

    @callback
    def _async_schedule_idle(self) -> None:
        """Arm the idle timer; it is cleared again when the link has no right to live."""
        self._async_cancel_idle()
        if self.idle_timeout <= 0 or not self.client.connected:
            return
        self._idle_handle = self.hass.loop.call_later(self.idle_timeout, self._async_idle_expired)

    @callback
    def _async_cancel_idle(self) -> None:
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None

    @callback
    def _async_idle_expired(self) -> None:
        """Release the link once no traffic happened for ``idle_timeout``."""
        self._idle_handle = None
        if not self.client.connected or self.last_activity is None:
            return
        remaining = self.last_activity + self.idle_timeout - time.time()
        if remaining > 0:
            self._idle_handle = self.hass.loop.call_later(remaining, self._async_idle_expired)
            return
        _LOGGER.debug("Releasing idle connection to %s", self.address)
        self.hass.async_create_task(self.async_disconnect(), "jomoo idle disconnect")

    def decode(self, data: bytes) -> list[tuple[int, bytes]]:
        """Split a notification into ``(cmd, payload)`` pairs."""
        if self.protocol_id == PROTOCOL_XIAOMU:
            return decode_frames(data)
        return decode_fc_frames(data, self.protocol_id)

    # --- inbound --------------------------------------------------------
    @callback
    def _async_handle_notification(self, data: bytes) -> None:
        self._last_seen_event.set()
        self._async_touch()
        changed = False
        for cmd, payload in self.decode(data):
            kind = self.protocol.apply(self.data, cmd, payload)
            # E2 supplies gesture/night light; FA supplies wind and wide wash.
            if (
                self.protocol_id == PROTOCOL_XIAOMU
                and self.profile.type_code == "237899"
                and (
                    (cmd == CMD_QUERY_STATE and len(payload) >= 4)
                    or (cmd == CMD_QUERY_PARAMS and len(payload) >= 8)
                )
            ):
                self._param_reports.add(cmd)
                if self._param_reports == {CMD_QUERY_STATE, CMD_QUERY_PARAMS}:
                    self._params_ready.set()
            if kind is not None:
                changed = True
                _LOGGER.debug("Handled %s: %s", kind, payload.hex(" "))
        if changed:
            self.data.last_seen = time.time()
            self.data.resolve_optimistic()
            self.async_set_updated_data(self.data)
            self._async_notify_link()

    @callback
    def _async_handle_disconnect(self) -> None:
        self._async_cancel_idle()
        self._async_mark_disconnected(expected=self._releasing)

    # --- outbound -------------------------------------------------------
    async def async_send_raw(self, frame: bytes) -> None:
        """Write a raw frame, converting transport errors."""
        try:
            await self.client.async_write(frame)
        except JomooConnectionError as err:
            self.available = False
            self.async_set_update_error(UpdateFailed(str(err)))
            raise
        self._async_touch()

    def action_frame(self, action: str) -> bytes:
        """Build the frame for a named action in the device's protocol."""
        handler = self.protocol
        # 0xF3F4 action frames (``_startToiletFunction``) repeat the whole
        # parameter block, so the current state is part of the frame.
        state_args: tuple[Any, ...] = (self.data,) if self.protocol_id == PROTOCOL_XIAOMU else ()
        # The 0xF3F4 start_flush takes ``(large, state)`` while the 0xFC
        # handlers only take ``(large,)``: pass the state by keyword so the
        # positional tuple can never collide with ``large``.
        flush_kwargs: dict[str, Any] = {"state": state_args[0]} if state_args else {}
        builders = {
            "cover": getattr(handler, "start_cover", None),
            "ring": getattr(handler, "start_ring", None),
            "cover_close": getattr(handler, "close_cover", None),
            "ring_close": getattr(handler, "close_ring", None),
            "flush_large": lambda: handler.start_flush(large=True, **flush_kwargs),
            "flush_small": lambda: handler.start_flush(large=False, **flush_kwargs),
            "hip_wash": getattr(handler, "start_hip_wash", None),
            "woman_wash": getattr(handler, "start_woman_wash", None),
            "dry": getattr(handler, "start_dry", None),
            "stop": getattr(handler, "stop_clean", None),
            "self_clean": getattr(handler, "start_self_clean", None),
            "self_clean_stop": getattr(handler, "stop_self_clean", None),
            "bubble": getattr(handler, "bubble_frame", None),
            "deodorization": getattr(handler, "deodorize", None),
        }
        builder = builders.get(action)
        if builder is None:
            raise ValueError(f"action {action!r} not supported by {self.protocol_id}")
        if action in ("flush_large", "flush_small", "bubble"):
            # bubble_frame() and the flush lambdas take no state argument.
            return builder()
        return builder(*state_args)

    async def _async_require_params(self) -> None:
        """Do not use an unrelated notification as a settings snapshot."""
        if self.profile.type_code != "237899":
            if self.data.last_seen is None:
                await self.async_refresh_state()
            return
        if not self.client.connected:
            self._param_reports.clear()
            self._params_ready.clear()
        if self._params_ready.is_set():
            return
        if not await self.async_connect():
            raise JomooConnectionError("Cannot read toilet settings")
        # A connection schedules an initial query. Retry if that task has ended.
        if self._pending is None or self._pending.done():
            for frame in self.protocol.poll_frames():
                await self.async_send_raw(frame)
        try:
            await asyncio.wait_for(self._params_ready.wait(), REFRESH_TIMEOUT)
        except TimeoutError as err:
            raise JomooConnectionError("Incomplete E2/FA settings; write cancelled") from err
        if not self._params_ready.is_set() or not self.client.connected:
            raise JomooConnectionError("Disconnected while reading settings")

    async def async_send_action(self, cmd: int | str) -> None:
        """Send a clean/dry/flush action command."""
        # Never delay a stop command for a settings read. Bubble is a sub-action.
        if self.protocol_id == PROTOCOL_XIAOMU and cmd not in (
            "bubble",
            "stop",
            "self_clean_stop",
            "ring_close",
            CMD_STOP,
        ):
            await self._async_require_params()
        if isinstance(cmd, str):
            frame = self.action_frame(cmd)
        elif self.protocol_id == PROTOCOL_XIAOMU:
            frame = build_action(cmd, state=self.data)
        else:
            frame = self.protocol.build(cmd)  # type: ignore[attr-defined]
        await self.async_send_raw(frame)
        self._async_schedule_refresh()

    async def async_send_sub_action(self, sub: int, value: int) -> None:
        """Send a 0xF3F4 sub action, mapped when the protocol supports it."""
        builder = getattr(self.protocol, "sub_action_frame", None)
        if builder is None:
            _LOGGER.debug(
                "Protocol %s has no sub action support, ignoring 0x%02X",
                self.protocol_id,
                sub,
            )
            return
        await self.async_send_frame(builder(sub, value))

    async def async_send_frame(self, frame: bytes) -> None:
        """Send a pre-built frame (bubbling, sub actions ...)."""
        await self.async_send_raw(frame)
        self._async_schedule_refresh()

    @callback
    def async_apply_local(self, **values: Any) -> None:
        """Apply values locally so the UI reacts before the device answers."""
        for key, value in values.items():
            self.data.set_optimistic(key, value)
        self.async_set_updated_data(self.data)

    async def async_send_param_update(self, **values: Any) -> None:
        """Apply *values*, send the matching write, then refresh."""
        if self.protocol_id == PROTOCOL_XIAOMU and any(
            key not in _XIAOMU_SUB_KEYS for key in values
        ):
            await self._async_require_params()
        self.async_apply_local(**values)
        if self.protocol_id == PROTOCOL_XIAOMU:
            frames = self._xiaomu_param_frames(values)
        else:
            frames = self._param_frames(values)
        if not frames:
            _LOGGER.debug(
                "Protocol %s cannot write %s, skipping",
                self.protocol_id,
                values,
            )
            return
        for frame in frames:
            _LOGGER.debug("Parameter update %s -> %s", values, frame.hex(" "))
            await self.async_send_raw(frame)
        self._async_schedule_refresh()

    def _xiaomu_param_frames(self, values: dict[str, Any]) -> list[bytes]:
        """Build the 0xF3F4 write frames for *values* (see module tables)."""
        frames: list[bytes] = []
        full_sent = False
        woman_sent = False
        for key, raw in values.items():
            value = int(raw or 0)
            if key in _XIAOMU_SUB_KEYS:
                sub, on, off = _XIAOMU_SUB_KEYS[key]
                frames.append(build_sub_action(sub, on if value else off))
            elif key in _XIAOMU_CMD_KEYS:
                frames.append(build_full_param_frame(self.data, cmd=_XIAOMU_CMD_KEYS[key]))
            elif key in _XIAOMU_WOMAN_KEYS:
                if not woman_sent:
                    frames.append(build_param_frame(self.data, woman=True, cmd=CMD_PARAM_FULL))
                    woman_sent = True
            elif not full_sent:
                frames.append(build_full_param_frame(self.data, cmd=CMD_PARAM_FULL))
                full_sent = True
        return frames

    def _param_frames(self, values: dict[str, Any]) -> list[bytes]:
        """Build the per-field write frames of the 0xFC protocol families."""
        handler = self.protocol
        frames: list[bytes] = []
        pending = dict(values)
        for key, (method, *channel) in _LEVEL_SETTERS.items():
            if key not in pending:
                continue
            setter = getattr(handler, method, None)
            if setter is None:
                continue
            frame = setter(*channel, int(pending.pop(key)))
            if frame is not None:
                frames.append(frame)
        for key, value in pending.items():
            setter_name = _PARAM_SETTERS.get(key)
            setter = getattr(handler, setter_name, None) if setter_name else None
            if setter is None:
                continue
            frames.append(setter(bool(value)))
        return frames

    def _async_schedule_refresh(self, delay: float = 1.5, *, initial: bool = False) -> None:
        """Ask the device for fresh state shortly after an action.

        ``initial`` is used right after the link comes up: the handshake frames
        of :meth:`Protocol.initial_frames` are sent first, then the query.
        """
        if self._pending is not None and not self._pending.done():
            return
        self._pending = self.hass.async_create_task(
            self._async_delayed_refresh(delay, initial), "jomoo refresh"
        )

    async def _async_delayed_refresh(self, delay: float, initial: bool = False) -> None:
        if delay > 0:
            await asyncio.sleep(delay)
        if not self.client.connected:
            return
        frames = list(self.protocol.initial_frames() if initial else ())
        frames.extend(self.protocol.poll_frames())
        try:
            for frame in frames:
                await self.async_send_raw(frame)
                await asyncio.sleep(FRAME_GAP)
        except JomooConnectionError:
            _LOGGER.debug("State refresh failed for %s", self.address)

    # --- convenience for entities --------------------------------------
    @property
    def mode_name(self) -> str | None:
        """Return the currently running wash mode."""
        if self.data.clean_mode_id:
            return clean_mode_name(self.data.clean_mode_id)
        return None


__all__ = ["JomooCoordinator"]
