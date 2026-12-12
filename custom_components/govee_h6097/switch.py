"""Switch platform for Govee TV Backlight 3 Lite (H6097)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_CONNECTION_MODE,
    CONF_MAC,
    CONF_MEDIA_ART_BOOST,
    CONF_MEDIA_ART_SYNC,
    CONF_MEDIA_ART_TRANSITION,
    CONNECTION_MODE_ON_DEMAND,
    CONNECTION_MODE_PERSISTENT,
    DOMAIN,
)
from .coordinator import GoveeH6097Coordinator
from .entity import GoveeH6097Entity
from .govee.state import GoveeH6097State


@dataclass(frozen=True, kw_only=True)
class GoveeH6097SwitchDescription(SwitchEntityDescription):
    """Describes a boolean feature toggle on the H6097."""

    value_fn: Callable[[GoveeH6097State], bool]
    set_fn: Callable[[GoveeH6097Coordinator, bool], Awaitable[bool]]


SWITCH_DESCRIPTIONS: tuple[GoveeH6097SwitchDescription, ...] = (
    GoveeH6097SwitchDescription(
        key="gradual_transition",
        name="Smooth color transition",
        icon="mdi:gradient-horizontal",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.gradual_transition,
        set_fn=lambda c, v: c.async_set_gradual(v),
    ),
    GoveeH6097SwitchDescription(
        key="video_sound_effects",
        name="Video sound effects",
        icon="mdi:surround-sound",
        value_fn=lambda s: s.video.sound_effects,
        set_fn=lambda c, v: c.async_set_video_mode(sound_effects=v),
    ),
    GoveeH6097SwitchDescription(
        key="black_border_remove",
        name="Black border removal",
        icon="mdi:crop-free",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.black_border_remove,
        set_fn=lambda c, v: c.async_set_black_border_remove(v),
    ),
    GoveeH6097SwitchDescription(
        key="blank_screen_detect",
        name="Blank screen detection",
        icon="mdi:television-off",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.video.blank_screen.enabled,
        set_fn=lambda c, v: c.async_set_blank_screen_detect(v),
    ),
    GoveeH6097SwitchDescription(
        key="music_auto_color",
        name="Music auto color",
        icon="mdi:auto-fix",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.music.auto_color,
        set_fn=lambda c, v: c.async_set_music_mode(auto_color=v),
    ),
    GoveeH6097SwitchDescription(
        key="music_dynamic_rhythm",
        name="Music dynamic rhythm",
        icon="mdi:pulse",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda s: s.music.dynamic,
        set_fn=lambda c, v: c.async_set_music_mode(dynamic=v),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GoveeH6097Coordinator = hass.data[DOMAIN][entry.entry_id]
    name: str = entry.data.get(CONF_NAME, "Govee H6097")

    entities: list[SwitchEntity] = [
        GoveeH6097ConnectionModeSwitch(coordinator, entry, name),
        GoveeH6097MediaArtSyncSwitch(coordinator, entry, name),
        GoveeH6097MediaArtBoostSwitch(coordinator, entry, name),
        GoveeH6097MediaArtTransitionSwitch(coordinator, entry, name),
        *(
            GoveeH6097FeatureSwitch(coordinator, entry, name, desc)
            for desc in SWITCH_DESCRIPTIONS
        ),
    ]
    async_add_entities(entities)


class GoveeH6097ConnectionModeSwitch(GoveeH6097Entity, SwitchEntity):
    """Runtime toggle between persistent and on-demand BLE connection mode."""

    _attr_icon = "mdi:bluetooth-connect"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_persistent_connection"
        self._attr_name = "Persistent connection"

    @property
    def available(self) -> bool:
        # Always allow toggling connection mode even if currently disconnected
        return True

    @property
    def is_on(self) -> bool:
        return self._coordinator.connection_mode == CONNECTION_MODE_PERSISTENT

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_mode(CONNECTION_MODE_PERSISTENT)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_mode(CONNECTION_MODE_ON_DEMAND)

    async def _set_mode(self, mode: str) -> None:
        await self._coordinator.async_set_connection_mode(mode)
        new_options = {**self._entry.options, CONF_CONNECTION_MODE: mode}
        self.hass.config_entries.async_update_entry(self._entry, options=new_options)
        self.async_write_ha_state()


class GoveeH6097MediaArtSyncSwitch(GoveeH6097Entity, SwitchEntity):
    """Toggle automatic album-art dynamic scene syncing from the configured media player."""

    _attr_icon = "mdi:music-box-multiple"

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_media_art_sync"
        self._attr_name = "Media art sync"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self._coordinator.media_art_sync_enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "media_player": self._coordinator.media_player_entity_id,
            "style": self._coordinator.media_art_style.value,
            "speed": self._coordinator.media_art_speed,
            "color_boost": self._coordinator.media_art_color_boost,
            "transition": self._coordinator.media_art_transition,
            "last_extracted_colors": self._coordinator.last_extracted_colors,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_sync(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_sync(False)

    async def _set_sync(self, enabled: bool) -> None:
        await self._coordinator.async_set_media_art_sync(enabled)
        new_options = {**self._entry.options, CONF_MEDIA_ART_SYNC: enabled}
        self.hass.config_entries.async_update_entry(self._entry, options=new_options)
        self.async_write_ha_state()


class GoveeH6097MediaArtBoostSwitch(GoveeH6097Entity, SwitchEntity):
    """Toggle LED gamma (2.2) color saturation boost for media-art palettes."""

    _attr_icon = "mdi:palette-advanced"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_media_art_color_boost"
        self._attr_name = "Media art color boost"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self._coordinator.media_art_color_boost

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_boost(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_boost(False)

    async def _set_boost(self, enabled: bool) -> None:
        await self._coordinator.async_set_media_art_boost(enabled)
        new_options = {**self._entry.options, CONF_MEDIA_ART_BOOST: enabled}
        self.hass.config_entries.async_update_entry(self._entry, options=new_options)
        self.async_write_ha_state()


class GoveeH6097MediaArtTransitionSwitch(GoveeH6097Entity, SwitchEntity):
    """Toggle soft dip-and-bloom brightness transition when album art changes."""

    _attr_icon = "mdi:transition"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_media_art_transition"
        self._attr_name = "Media art smooth transition"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self._coordinator.media_art_transition

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_transition(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_transition(False)

    async def _set_transition(self, enabled: bool) -> None:
        await self._coordinator.async_set_media_art_transition(enabled)
        new_options = {**self._entry.options, CONF_MEDIA_ART_TRANSITION: enabled}
        self.hass.config_entries.async_update_entry(self._entry, options=new_options)
        self.async_write_ha_state()


class GoveeH6097FeatureSwitch(GoveeH6097Entity, SwitchEntity):
    """Generic switch entity backed by GoveeH6097SwitchDescription."""

    entity_description: GoveeH6097SwitchDescription

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
        description: GoveeH6097SwitchDescription,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self.entity_description = description
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_{description.key}"

    @property
    def is_on(self) -> bool:
        return self.entity_description.value_fn(self._coordinator.state)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.entity_description.set_fn(self._coordinator, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.entity_description.set_fn(self._coordinator, False)
