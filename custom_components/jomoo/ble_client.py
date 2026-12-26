"""BLE transport for JOMOO devices.

The client owns the GATT connection, serialises writes and forwards inbound
notifications.  Connection setup uses Home Assistant's ``bluetooth`` helpers so
both a local adapter and ESPHome Bluetooth proxies are supported out of the box.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    close_stale_connections_by_address,
    establish_connection,
)
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_register_callback,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from .const import CHARACTERISTIC_UUID, SERVICE_UUID

_LOGGER = logging.getLogger(__name__)

WRITE_TIMEOUT = 10.0
MAX_WRITE_ATTEMPTS = 3


class JomooConnectionError(Exception):
    """Raised when the device cannot be reached."""


class JomooBleClient:
    """Manage the BLE link to one toilet."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        on_notification: Callable[[bytes], None],
        on_disconnect: Callable[[], None],
        connect_timeout: float = 20.0,
    ) -> None:
        self.hass = hass
        self.address = address
        self._on_notification = on_notification
        self._on_disconnect = on_disconnect
        self._connect_timeout = connect_timeout
        self._client: BleakClientWithServiceCache | None = None
        self._write_lock = asyncio.Lock()
        self._unregister_callback: CALLBACK_TYPE | None = None
        self._connect_lock = asyncio.Lock()
        self._closing = False
        # True only while somebody wants the link up.  An advertisement must
        # never reconnect on its own once the link was released on purpose,
        # otherwise the toilet would be occupied permanently.
        self._wanted = False

    # --- lifecycle ------------------------------------------------------
    @property
    def connected(self) -> bool:
        """Return True when the GATT link is up."""
        return self._client is not None and self._client.is_connected

    @property
    def wanted(self) -> bool:
        """Return True while the link is expected to stay up."""
        return self._wanted

    async def async_connect(self, *, wanted: bool = True) -> None:
        """Connect to the device, raising :class:`JomooConnectionError`.

        ``wanted`` marks the link as requested so that a dropped connection is
        restored as soon as the device advertises again.
        """
        if wanted:
            self._wanted = True
        async with self._connect_lock:
            if self.connected:
                return
            device = async_ble_device_from_address(
                self.hass, self.address.upper(), connectable=True
            )
            if device is None:
                device = async_ble_device_from_address(self.hass, self.address, connectable=True)
            if device is None:
                raise JomooConnectionError(f"{self.address} is not in range")
            await self._async_prefer_le_bearer(device)
            await close_stale_connections_by_address(self.address.upper())
            _LOGGER.debug("Connecting to %s", self.address)
            try:
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    device,
                    self.address,
                    disconnected_callback=self._handle_disconnect,
                    services=[SERVICE_UUID],
                    timeout=self._connect_timeout,
                )
            except (BleakError, TimeoutError) as err:
                raise JomooConnectionError(str(err)) from err
            self._client = client
            try:
                await client.start_notify(CHARACTERISTIC_UUID, self._handle_notify)
            except (BleakError, EOFError) as err:
                await self.async_disconnect()
                raise JomooConnectionError(f"notify failed: {err}") from err
            _LOGGER.debug("Connected to %s", self.address)

    async def _async_prefer_le_bearer(self, device: object) -> None:
        """Make BlueZ connect over LE instead of paging over BR/EDR first.

        Some BLE-only peripherals advertise Flags 0x02, which makes BlueZ
        believe BR/EDR is supported.  With the default PreferredBearer of
        ``last-used`` BlueZ then tries classic Bluetooth first, the page
        times out after ~5 s, the temporary device object is removed and
        the pending Connect call never receives a reply.  Requesting the LE
        bearer explicitly makes the connection succeed right away.
        """
        details = getattr(device, "details", None)
        if not isinstance(details, dict):
            return
        path = details.get("path")
        if not isinstance(path, str):
            adapter = (details.get("props") or {}).get("Adapter")
            if isinstance(adapter, str):
                path = f"{adapter}/dev_{self.address.upper().replace(':', '_')}"
        if not isinstance(path, str) or not path.startswith("/org/bluez/"):
            return
        try:
            from dbus_fast import BusType, Message, MessageType, Variant
            from dbus_fast.aio import MessageBus
        except ImportError:
            return
        try:
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        except Exception:
            _LOGGER.debug("Could not reach the D-Bus system bus for %s", self.address)
            return
        try:
            reply = await bus.call(
                Message(
                    destination="org.bluez",
                    path=path,
                    interface="org.freedesktop.DBus.Properties",
                    member="Set",
                    signature="ssv",
                    body=["org.bluez.Device1", "PreferredBearer", Variant("s", "le")],
                )
            )
            if reply.message_type is not MessageType.METHOD_RETURN:
                _LOGGER.debug(
                    "Could not set PreferredBearer=le on %s: %s",
                    self.address,
                    reply.error_name,
                )
        except Exception as err:
            _LOGGER.debug("Could not set PreferredBearer=le on %s: %s", self.address, err)
        finally:
            bus.disconnect()

    async def async_disconnect(self) -> None:
        """Tear the link down without triggering a reconnect."""
        self._wanted = False
        client, self._client = self._client, None
        if client is None:
            return
        self._closing = True
        try:
            if client.is_connected:
                await client.stop_notify(CHARACTERISTIC_UUID)
            await client.disconnect()
        except (TimeoutError, BleakError, EOFError):
            _LOGGER.debug("Ignoring error while disconnecting %s", self.address)
        finally:
            self._closing = False

    @callback
    def async_register_reconnect(self) -> None:
        """Reconnect as soon as the device advertises again."""
        if self._unregister_callback is not None:
            return

        @callback
        def _on_advertisement(
            service_info: BluetoothServiceInfoBleak, change: BluetoothChange
        ) -> None:
            if self.connected or self._closing or not self._wanted:
                return
            _LOGGER.debug("Advertisement from %s, reconnecting", self.address)
            self.hass.async_create_task(self.async_connect(), f"jomoo reconnect {self.address}")

        self._unregister_callback = async_register_callback(
            self.hass,
            _on_advertisement,
            BluetoothCallbackMatcher(address=self.address.upper(), connectable=True),
            BluetoothScanningMode.PASSIVE,
        )

    @callback
    def async_unregister_reconnect(self) -> None:
        if self._unregister_callback is not None:
            self._unregister_callback()
            self._unregister_callback = None

    # --- IO -------------------------------------------------------------
    async def async_write(self, frame: bytes) -> None:
        """Write a frame, raising :class:`JomooConnectionError` on failure."""
        if not self.connected:
            await self.async_connect(wanted=False)
        client = self._client
        if client is None:  # pragma: no cover - defensive
            raise JomooConnectionError("not connected")
        async with self._write_lock:
            last_error: Exception | None = None
            for attempt in range(MAX_WRITE_ATTEMPTS):
                try:
                    await client.write_gatt_char(CHARACTERISTIC_UUID, frame, response=False)
                    _LOGGER.debug("TX %s: %s", self.address, frame.hex(" "))
                    return
                except (TimeoutError, BleakError, EOFError) as err:
                    last_error = err
                    _LOGGER.debug(
                        "Write attempt %s/%s failed: %s",
                        attempt + 1,
                        MAX_WRITE_ATTEMPTS,
                        err,
                    )
                    await asyncio.sleep(0.3 * (attempt + 1))
                    try:
                        await asyncio.wait_for(
                            client.write_gatt_char(CHARACTERISTIC_UUID, frame, response=True),
                            WRITE_TIMEOUT,
                        )
                        return
                    except (TimeoutError, BleakError, EOFError):
                        continue
            raise JomooConnectionError(f"write failed: {last_error}")

    # --- callbacks ------------------------------------------------------
    @callback
    def _handle_notify(self, _sender: object, data: bytearray) -> None:
        _LOGGER.debug("RX %s: %s", self.address, bytes(data).hex(" "))
        self._on_notification(bytes(data))

    @callback
    def _handle_disconnect(self, _client: BleakClientWithServiceCache) -> None:
        if self._closing:
            return
        _LOGGER.debug("Disconnected from %s", self.address)
        self._client = None
        self._on_disconnect()
