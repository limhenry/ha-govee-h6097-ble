"""Number platform for Govee TV Backlight 3 Lite (H6097)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, EntityCategory, PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_MAC, DOMAIN
from .coordinator import GoveeH6097Coordinator
from .entity import GoveeH6097Entity
from .govee.state import GoveeH6097State


@dataclass(frozen=True, kw_only=True)
class GoveeH6097NumberDescription(NumberEntityDescription):
    """Describes a numeric control on the H6097."""

    value_fn: Callable[[GoveeH6097State], int]
    set_fn: Callable[[GoveeH6097Coordinator, int], Awaitable[bool]]


NUMBER_DESCRIPTIONS: tuple[GoveeH6097NumberDescription, ...] = (
    GoveeH6097NumberDescription(
        key="video_saturation",
        name="Video saturation",
        icon="mdi:invert-colors",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.video.saturation,
        set_fn=lambda c, v: c.async_set_video_mode(saturation=v),
    ),
    GoveeH6097NumberDescription(
        key="video_relative_brightness",
        name="Video relative brightness",
        icon="mdi:brightness-6",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.video.whole_relative_brightness,
        set_fn=lambda c, v: c.async_set_video_whole_brightness(v),
    ),
    GoveeH6097NumberDescription(
        key="video_white_balance",
        name="Video white balance",
        icon="mdi:white-balance-auto",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.white_balance,
        set_fn=lambda c, v: c.async_set_white_balance(v),
    ),
    GoveeH6097NumberDescription(
        key="video_sound_sensitivity",
        name="Video sound sensitivity",
        icon="mdi:microphone",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.sound_sensitivity,
        set_fn=lambda c, v: c.async_set_video_mode(sound_sensitivity=v),
    ),
    GoveeH6097NumberDescription(
        key="video_brightness_left",
        name="Video brightness left",
        icon="mdi:border-left-variant",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.side_brightness.left,
        set_fn=lambda c, v: c.async_set_side_brightness(left=v),
    ),
    GoveeH6097NumberDescription(
        key="video_brightness_top",
        name="Video brightness top",
        icon="mdi:border-top-variant",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.side_brightness.top,
        set_fn=lambda c, v: c.async_set_side_brightness(top=v),
    ),
    GoveeH6097NumberDescription(
        key="video_brightness_right",
        name="Video brightness right",
        icon="mdi:border-right-variant",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.side_brightness.right,
        set_fn=lambda c, v: c.async_set_side_brightness(right=v),
    ),
    GoveeH6097NumberDescription(
        key="video_brightness_bottom",
        name="Video brightness bottom",
        icon="mdi:border-bottom-variant",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.side_brightness.bottom,
        set_fn=lambda c, v: c.async_set_side_brightness(bottom=v),
    ),
    GoveeH6097NumberDescription(
        key="music_sensitivity",
        name="Music sensitivity",
        icon="mdi:waveform",
        native_min_value=0,
        native_max_value=99,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.music.sensitivity,
        set_fn=lambda c, v: c.async_set_music_mode(sensitivity=v),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GoveeH6097Coordinator = hass.data[DOMAIN][entry.entry_id]
    name: str = entry.data.get(CONF_NAME, "Govee H6097")
    async_add_entities(
        GoveeH6097Number(coordinator, entry, name, desc)
        for desc in NUMBER_DESCRIPTIONS
    )


class GoveeH6097Number(GoveeH6097Entity, NumberEntity):
    """Generic number entity backed by GoveeH6097NumberDescription."""

    entity_description: GoveeH6097NumberDescription

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
        description: GoveeH6097NumberDescription,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self.entity_description = description
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_{description.key}"

    @property
    def native_value(self) -> float:
        return float(self.entity_description.value_fn(self._coordinator.state))

    async def async_set_native_value(self, value: float) -> None:
        await self.entity_description.set_fn(self._coordinator, round(value))
