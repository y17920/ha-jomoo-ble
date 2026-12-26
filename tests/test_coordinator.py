"""Regression tests for BLE action dispatch and ZD6350 settings snapshots."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.jomoo import coordinator as module
from custom_components.jomoo.ble_client import JomooConnectionError
from custom_components.jomoo.model import DeviceProfile
from custom_components.jomoo.protocol.frame import encode_frame

E2 = encode_frame(0xE2, bytes.fromhex("3E 53 B2 24"), src=0x21, dst=0x92)
FA = encode_frame(0xFA, bytes.fromhex("3E 53 B2 24 A1 00 00 31"), src=0x21, dst=0x92)


def _coordinator(protocol=0):
    profile = DeviceProfile.from_type_code("237899")
    profile.ble_protocol = protocol
    entry = SimpleNamespace(options={}, data={})
    coordinator = module.JomooCoordinator(MagicMock(), entry, "AA:BB:CC:DD:EE:FF", profile)
    coordinator.client = MagicMock(connected=True, async_write=AsyncMock())
    coordinator.async_set_updated_data = MagicMock()
    coordinator._async_schedule_refresh = MagicMock()
    coordinator.idle_timeout = 0
    return coordinator


@pytest.mark.parametrize("protocol", [0, 1, 2])
@pytest.mark.asyncio
async def test_flush_dispatch(protocol):
    coordinator = _coordinator(protocol)
    if protocol == 0:
        coordinator._async_handle_notification(E2 + FA)
        assert coordinator.action_frame("bubble") == coordinator.protocol.bubble_frame()
    for name, large in [("flush_large", True), ("flush_small", False)]:
        await coordinator.async_send_action(name)
        kwargs = {"state": coordinator.data} if protocol == 0 else {}
        expected = coordinator.protocol.start_flush(large=large, **kwargs)
        coordinator.client.async_write.assert_awaited_with(expected)


@pytest.mark.asyncio
async def test_incomplete_settings_block_writes_but_not_stop(monkeypatch):
    coordinator = _coordinator()
    monkeypatch.setattr(module, "REFRESH_TIMEOUT", 0)
    coordinator._async_handle_notification(E2 + encode_frame(0xFA, bytes(7)))
    with pytest.raises(JomooConnectionError, match="Incomplete E2/FA"):
        await coordinator.async_send_param_update(seat_temp_level=4)
    assert coordinator.data.seat_temp_level == 0
    with pytest.raises(JomooConnectionError, match="Incomplete E2/FA"):
        await coordinator.async_send_action("flush_large")
    assert [call.args[0][5] for call in coordinator.client.async_write.await_args_list] == [
        0xE2,
        0xE2,
    ]
    await coordinator.async_send_action("stop")
    assert coordinator.client.async_write.await_args.args[0][5] == 0x00


@pytest.mark.asyncio
async def test_update_waits_for_both_reports_and_disconnect_resets_snapshot():
    coordinator = _coordinator()

    async def reply(frame):
        if frame[5] == 0xE2:
            coordinator._async_handle_notification(FA)
            assert not coordinator._params_ready.is_set()
            coordinator._async_handle_notification(E2)

    coordinator.client.async_write.side_effect = reply
    await coordinator.async_send_param_update(seat_temp_level=4)
    writes = coordinator.client.async_write.await_args_list
    assert len(writes) == 2
    assert writes[1].args[0][5:12] == bytes.fromhex("19 3E 54 B2 10 00 20")
    coordinator._async_mark_disconnected(expected=True)
    coordinator._async_handle_notification(E2)
    assert not coordinator._params_ready.is_set()
