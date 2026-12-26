"""Tests for the config flow.

The Bluetooth layer is faked, so the whole flow runs without a radio.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jomoo.config_flow import _type_code
from custom_components.jomoo.const import DOMAIN

ADDRESS = "aa:bb:cc:dd:ee:01"
DEVICE_NAME = "JOMOO-ABCD"
SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"

# Advertisement payload with the model code at bytes 9-11.
SERVICE_DATA = bytes.fromhex("0102030405060708") + bytes.fromhex("0f3f4a")


def _service_info(address: str = ADDRESS, name: str = DEVICE_NAME):
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=-60,
        manufacturer_data={},
        service_data={SERVICE_UUID: SERVICE_DATA},
        service_uuids=[],
        source="local",
        device=MagicMock(),
        advertisement=MagicMock(
            local_name=name,
            service_data={SERVICE_UUID: SERVICE_DATA},
            manufacturer_data={},
            rssi=-60,
        ),
        time=0,
        connectable=True,
        tx_power=None,
    )


@pytest.mark.parametrize("name", ["JOMOO_SMART_237899", "JMMO-SMART-237899"])
def test_known_smart_name_takes_priority(name):
    assert _type_code(_service_info(name=name)) == "237899"


@pytest.fixture(autouse=True)
def mock_discovered_service_info():
    """Return no cached advertisements for the manual entry steps.

    ``async_discovered_service_info()`` reads Home Assistant's live Bluetooth
    manager.  The suites stub the ``bluetooth`` dependency itself (see
    ``conftest.py``), so there is no manager to query; the flows must therefore
    see an empty history and fall back to the plain MAC text field.
    """
    with patch(
        "custom_components.jomoo.config_flow.async_discovered_service_info",
        return_value=[],
    ):
        yield


@pytest.fixture
def mock_setup_entry():
    """Skip the actual integration setup during flow tests."""
    with patch("custom_components.jomoo.async_setup_entry", return_value=True) as setup:
        yield setup


async def test_bluetooth_discovery(hass: HomeAssistant, mock_setup_entry) -> None:
    """A broadcast from a JOMOO device creates a discovery flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_BLUETOOTH,
            "unique_id": ADDRESS,
        },
        data=_service_info(),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == DEVICE_NAME
    assert result["data"]["address"] == ADDRESS
    assert result["data"]["type_code"] == "010203"
    assert mock_setup_entry.called


async def test_bluetooth_non_jomoo_aborts(hass: HomeAssistant) -> None:
    """Devices with an unrelated name are ignored."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_BLUETOOTH,
            "unique_id": ADDRESS,
        },
        data=_service_info(name="SomeSpeaker"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_jomoo"


async def test_bluetooth_duplicate_aborts(hass: HomeAssistant) -> None:
    """Discovering a known device aborts instead of creating a second entry."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        data={"address": ADDRESS},
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_BLUETOOTH,
            "unique_id": ADDRESS,
        },
        data=_service_info(),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_manual_entry_rejects_bad_address(hass: HomeAssistant) -> None:
    """A malformed MAC address keeps the form open with an error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"address": "not-a-mac"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_address"}


async def test_manual_entry_success(hass: HomeAssistant, mock_setup_entry) -> None:
    """A valid manual address asks for confirmation, then creates the entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"address": "aa:bb:cc:dd:ee:02"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["address"] == "aa:bb:cc:dd:ee:02"
