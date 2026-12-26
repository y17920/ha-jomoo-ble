"""Selectors for JOMOO toilets."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    SUB_AUTO_COVER_SENSITIVE_OFF,
    SUB_AUTO_COVER_SENSITIVE_ON,
    SUB_FLIP_SENSE_DISTANCE,
)
from .coordinator import JomooCoordinator
from .entity import JomooEntity
from .model import DeviceProfile

TEMP_OPTIONS = ["常温", "最低", "偏低", "标准", "偏高", "最高"]
AIR_OPTIONS = ["常温", "低", "标准", "高"]
POSITION_OPTIONS = ["最后", "偏后", "标准", "偏前", "最前"]
# Water pressure levels are 1 based too (WaterPressValues in toilet_enum.js).
PRESSURE_OPTIONS = ["最弱", "偏弱", "标准", "偏强", "最强"]
WIND_SPEED_OPTIONS = ["1档", "2档", "3档", "4档", "5档"]
SENSITIVE_OPTIONS = ["关闭", "开启"]
# 0xEA reports the flip distance in a nibble, so at most 15 steps are valid.
SENSE_DISTANCE_OPTIONS = [f"{step}档" for step in range(1, 16)]


def _temp_options(profile: DeviceProfile) -> Sequence[str]:
    return TEMP_OPTIONS


@dataclass(frozen=True, kw_only=True)
class JomooSelectDescription(SelectEntityDescription):
    """Describe a selector mapped to one state field.

    ``action`` is set for values the device writes through a 0x1F sub action
    instead of the 0x19 parameter frame; it receives the raw option index.
    """

    state_key: str = ""
    options_map: Callable[[DeviceProfile], Sequence[str]] = _temp_options
    feature: str | None = None
    action: Callable[[JomooCoordinator, int], Awaitable[None]] | None = None


async def _set_cover_sensitive(coordinator: JomooCoordinator, index: int) -> None:
    """Toggle the auto flip sensitivity (16 = on, 17 = off)."""
    sub = SUB_AUTO_COVER_SENSITIVE_ON if index else SUB_AUTO_COVER_SENSITIVE_OFF
    coordinator.async_apply_local(auto_cover_sensitive=index)
    await coordinator.async_send_sub_action(sub, 0)


async def _set_sense_distance(coordinator: JomooCoordinator, index: int) -> None:
    """Write the flip sense distance; the device stores it 1 based."""
    distance = index + 1
    coordinator.async_apply_local(flip_sense_distance=distance)
    await coordinator.async_send_sub_action(SUB_FLIP_SENSE_DISTANCE, distance)


def _air_options(profile: DeviceProfile) -> Sequence[str]:
    return AIR_OPTIONS[: max(profile.max_wind_temp_level, 1) + 1]


def _position_options(profile: DeviceProfile) -> Sequence[str]:
    return POSITION_OPTIONS


def _pressure_options(profile: DeviceProfile) -> Sequence[str]:
    return PRESSURE_OPTIONS


def _wind_speed_options(profile: DeviceProfile) -> Sequence[str]:
    return WIND_SPEED_OPTIONS[: max(profile.max_wind_speed_level, 1)]


SELECTS: tuple[JomooSelectDescription, ...] = (
    JomooSelectDescription(
        key="water_temp",
        translation_key="water_temp",
        state_key="water_temp_level",
        options_map=_temp_options,
        icon="mdi:thermometer-water",
    ),
    JomooSelectDescription(
        key="seat_temp",
        translation_key="seat_temp",
        state_key="seat_temp_level",
        options_map=_temp_options,
        icon="mdi:seat-heater",
    ),
    JomooSelectDescription(
        key="air_temp",
        translation_key="air_temp",
        state_key="air_temp_level",
        options_map=_air_options,
        icon="mdi:thermometer",
    ),
    JomooSelectDescription(
        key="wind_speed",
        translation_key="wind_speed",
        state_key="wind_speed_level",
        options_map=_wind_speed_options,
        icon="mdi:fan",
        feature="has_wind_speed",
    ),
    JomooSelectDescription(
        key="hipwash_position",
        translation_key="hipwash_position",
        state_key="hipwash_nozzle_position",
        options_map=_position_options,
        icon="mdi:arrow-expand-horizontal",
    ),
    JomooSelectDescription(
        key="hipwash_pressure",
        translation_key="hipwash_pressure",
        state_key="hipwash_water_pressure",
        options_map=_pressure_options,
        icon="mdi:water-pump",
    ),
    JomooSelectDescription(
        key="woman_position",
        translation_key="woman_position",
        state_key="woman_nozzle_position",
        options_map=_position_options,
        icon="mdi:arrow-expand-horizontal",
    ),
    JomooSelectDescription(
        key="woman_pressure",
        translation_key="woman_pressure",
        state_key="woman_water_pressure",
        options_map=_pressure_options,
        icon="mdi:water-pump",
    ),
    JomooSelectDescription(
        key="auto_cover_sensitive",
        translation_key="auto_cover_sensitive",
        state_key="auto_cover_sensitive",
        options_map=lambda _profile: SENSITIVE_OPTIONS,
        icon="mdi:arrow-expand-vertical",
        feature="has_flip_cover_control",
        action=_set_cover_sensitive,
    ),
    JomooSelectDescription(
        key="flip_sense_distance",
        translation_key="flip_sense_distance",
        state_key="flip_sense_distance",
        options_map=lambda _profile: SENSE_DISTANCE_OPTIONS,
        icon="mdi:signal-distance-variant",
        feature="has_flip_cover_control",
        action=_set_sense_distance,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the toilets selectors."""
    coordinator: JomooCoordinator = entry.runtime_data
    profile = coordinator.profile
    async_add_entities(
        JomooSelect(coordinator, entry, description)
        for description in SELECTS
        if description.feature is None or getattr(profile, description.feature, False)
    )


class JomooSelect(JomooEntity, SelectEntity):
    """Selector writing one nibble of the parameter frame."""

    entity_description: JomooSelectDescription

    def __init__(self, coordinator, entry, description) -> None:
        super().__init__(coordinator, entry, description)
        self._options = list(description.options_map(coordinator.profile))
        self._attr_options = self._options

    @property
    def current_option(self) -> str | None:
        """Return the label for the current level."""
        value = getattr(self.coordinator.data, self.entity_description.state_key)
        if value is None:
            return None
        index = int(value) - _offset(self.entity_description)
        if 0 <= index < len(self._options):
            return self._options[index]
        return None

    async def async_select_option(self, option: str) -> None:
        """Connect if needed, then send the new level to the device."""
        description = self.entity_description
        index = self._options.index(option)

        async def _send() -> None:
            if description.action is not None:
                await description.action(self.coordinator, index)
                return
            await self.coordinator.async_send_param_update(
                **{description.state_key: index + _offset(description)}
            )

        await self._async_run(_send)


def _offset(description: JomooSelectDescription) -> int:
    """Nozzle position, pressure and sense distance levels are 1 based."""
    if description.state_key in (
        "hipwash_nozzle_position",
        "woman_nozzle_position",
        "hipwash_water_pressure",
        "woman_water_pressure",
        "flip_sense_distance",
    ):
        return 1
    return 0
