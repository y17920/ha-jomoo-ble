"""Config flow for the JOMOO integration."""

from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.device_registry import format_mac

from .const import (
    CONF_CONNECT_TIMEOUT,
    CONF_IDLE_DISCONNECT,
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_IDLE_DISCONNECT,
    DOMAIN,
    MAX_CONNECT_TIMEOUT,
    MAX_IDLE_DISCONNECT,
    MIN_CONNECT_TIMEOUT,
    MIN_IDLE_DISCONNECT,
    NAME_PREFIXES,
)
from .model import PROFILES, DeviceProfile

_LOGGER = logging.getLogger(__name__)


def _normalise_mac(value: str) -> str | None:
    """Return a canonical MAC address, or ``None`` when it is malformed.

    Users type addresses in any case and with or without separators; the value
    stored in the entry must match the one HA's Bluetooth stack reports.
    """
    cleaned = value.strip().replace("-", ":").replace(".", "").upper()
    if ":" not in cleaned and len(cleaned) == 12:
        cleaned = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    parts = cleaned.split(":")
    if len(parts) != 6 or any(len(part) != 2 for part in parts):
        return None
    try:
        int(cleaned.replace(":", ""), 16)
    except ValueError:
        return None
    return format_mac(cleaned)


def _is_jomoo(info: BluetoothServiceInfoBleak) -> bool:
    name = info.name or info.advertisement.local_name or ""
    return name.startswith(NAME_PREFIXES)


def _type_code(info: BluetoothServiceInfoBleak) -> str | None:
    """Extract the 6 digit type code from the advertisement.

    The mini program reads three bytes at offset 9 of the raw advertisement as
    the type code (``jmZtmxm``).  ``manufacturer_data`` values exclude the
    2 byte company id, so the value is looked up by its byte length and the
    code is taken from a service data payload as a fallback.
    """
    name = info.name or info.advertisement.local_name or ""
    match = re.search(r"SMART[_-](\d{6})", name)
    if match and match.group(1) in PROFILES:
        return match.group(1)
    advertisement = info.advertisement
    for payload in advertisement.service_data.values():
        if len(payload) >= 3:
            return bytes(payload[:3]).hex()
    for payload in advertisement.manufacturer_data.values():
        if len(payload) in (3, 4):
            return bytes(payload[:3]).hex()
        if len(payload) >= 6:
            return bytes(payload[2:5]).hex()
    return None


class JomooConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI configuration of a JOMOO toilet."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None
        self._address: str | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a device discovered by the bluetooth integration."""
        if not _is_jomoo(discovery_info):
            return self.async_abort(reason="not_jomoo")

        address = format_mac(discovery_info.address)
        await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()

        self._discovery = discovery_info
        self._address = address
        self.context["title_placeholders"] = {
            "name": discovery_info.name or address,
            "address": address,
        }
        self._display_profile = DeviceProfile.from_type_code(_type_code(discovery_info))
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to confirm adding the discovered device."""
        assert self._discovery is not None
        if user_input is not None:
            return self._async_create_entry()

        type_code = _type_code(self._discovery)
        profile = getattr(self, "_display_profile", None) or DeviceProfile.from_type_code(type_code)
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={
                "name": self._discovery.name or self._address,
                "address": self._address,
                "model": profile.title,
                "type_code": type_code or "未识别",
            },
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick a discovered device or enter a MAC address manually."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = _normalise_mac(user_input[CONF_ADDRESS])
            if address is None:
                errors["base"] = "invalid_address"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                self._address = address
                return await self.async_step_manual()
        else:
            discovered = {
                format_mac(info.address): f"{info.name or 'JOMOO'} ({info.address})"
                for info in async_discovered_service_info(self.hass, connectable=True)
                if _is_jomoo(info)
            }
            if discovered:
                return self.async_show_form(
                    step_id="user",
                    data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(discovered)}),
                    errors=errors,
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): str}),
            errors=errors,
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm a manually entered address."""
        assert self._address is not None
        if user_input is not None:
            return self._async_create_entry()
        type_code = None
        for info in async_discovered_service_info(self.hass, connectable=True):
            if format_mac(info.address) == self._address:
                type_code = _type_code(info)
                break
        profile = DeviceProfile.from_type_code(type_code)
        return self.async_show_form(
            step_id="manual",
            description_placeholders={
                "address": self._address,
                "model": profile.title,
                "type_code": type_code or "未识别",
            },
        )

    def _async_create_entry(self) -> ConfigFlowResult:
        address = self._address
        assert address is not None
        discovery = self._discovery
        type_code = _type_code(discovery) if discovery else None
        profile = DeviceProfile.from_type_code(type_code)
        name = (discovery.name if discovery else None) or profile.title
        return self.async_create_entry(
            title=name,
            data={
                CONF_ADDRESS: address,
                "type_code": type_code,
                "model": profile.model,
                "device_name": name,
                CONF_CONNECT_TIMEOUT: DEFAULT_CONNECT_TIMEOUT,
                CONF_IDLE_DISCONNECT: DEFAULT_IDLE_DISCONNECT,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return JomooOptionsFlow()


class JomooOptionsFlow(OptionsFlow):
    """Adjust the connection behaviour."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        entry = self.config_entry
        current_timeout = entry.options.get(
            CONF_CONNECT_TIMEOUT,
            entry.data.get(CONF_CONNECT_TIMEOUT, DEFAULT_CONNECT_TIMEOUT),
        )
        current_idle = entry.options.get(
            CONF_IDLE_DISCONNECT,
            entry.data.get(CONF_IDLE_DISCONNECT, DEFAULT_IDLE_DISCONNECT),
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CONNECT_TIMEOUT, default=current_timeout): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_CONNECT_TIMEOUT, max=MAX_CONNECT_TIMEOUT),
                    ),
                    vol.Required(CONF_IDLE_DISCONNECT, default=current_idle): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_IDLE_DISCONNECT, max=MAX_IDLE_DISCONNECT),
                    ),
                }
            ),
        )


__all__ = ["PROFILES", "JomooConfigFlow", "JomooOptionsFlow"]
