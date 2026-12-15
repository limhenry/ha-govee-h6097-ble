"""Select platform for Govee TV Backlight 3 Lite (H6097)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_MAC, DOMAIN
from .coordinator import GoveeH6097Coordinator
from .entity import GoveeH6097Entity
from .govee.state import (
    GoveeH6097State,
    MusicEffect,
    OperatingMode,
    PowerOnMemory,
    VideoArea,
    VideoContent,
)


@dataclass(frozen=True, kw_only=True)
class GoveeH6097SelectDescription(SelectEntityDescription):
    """Describes a Govee H6097 select entity."""

    value_fn: Callable[[GoveeH6097State], str]
    select_fn: Callable[[GoveeH6097Coordinator, str], Awaitable[bool]]


_MODE_LABELS = {
    OperatingMode.COLOR: "Color",
    OperatingMode.VIDEO: "Video",
    OperatingMode.SCENE: "Scene",
    OperatingMode.MUSIC: "Music",
    OperatingMode.MEDIA_ART: "Media Art",
}
_LABEL_TO_MODE = {v: k for k, v in _MODE_LABELS.items()}

_AREA_LABELS = {VideoArea.PART: "Part", VideoArea.ALL: "All"}
_LABEL_TO_AREA = {v: k for k, v in _AREA_LABELS.items()}

_CONTENT_LABELS = {VideoContent.MOVIE: "Movie", VideoContent.GAME: "Game"}
_LABEL_TO_CONTENT = {v: k for k, v in _CONTENT_LABELS.items()}

_MUSIC_LABELS = {
    MusicEffect.RHYTHM: "Rhythm",
    MusicEffect.ENERGIC: "Energic",
    MusicEffect.ROLLING: "Rolling",
    MusicEffect.SPECTRUM: "Spectrum",
    MusicEffect.BEAT: "Beat",
    MusicEffect.TORCH: "Torch",
    MusicEffect.RAINBOW_CIRCLE: "Rainbow Circle",
}
_LABEL_TO_MUSIC = {v: k for k, v in _MUSIC_LABELS.items()}


_POWER_MEMORY_LABELS = {
    PowerOnMemory.RESTORE: "Restore previous",
    PowerOnMemory.TURN_ON: "Turn on",
    PowerOnMemory.STAY_OFF: "Stay off",
}
_LABEL_TO_POWER_MEMORY = {v: k for k, v in _POWER_MEMORY_LABELS.items()}


OPERATING_MODE_DESCRIPTION = GoveeH6097SelectDescription(
    key="operating_mode",
    name="Operating mode",
    icon="mdi:palette-swatch",
    options=list(_MODE_LABELS.values()),
    value_fn=lambda s: _MODE_LABELS[s.mode],
    select_fn=lambda c, opt: c.async_set_operating_mode(_LABEL_TO_MODE[opt]),
)

SELECT_DESCRIPTIONS: tuple[GoveeH6097SelectDescription, ...] = (
    GoveeH6097SelectDescription(
        key="video_area",
        name="Video area",
        icon="mdi:view-grid-outline",
        options=list(_AREA_LABELS.values()),
        value_fn=lambda s: _AREA_LABELS[s.video.area],
        select_fn=lambda c, opt: c.async_set_video_mode(area=_LABEL_TO_AREA[opt]),
    ),
    GoveeH6097SelectDescription(
        key="video_content",
        name="Video content",
        icon="mdi:television-play",
        options=list(_CONTENT_LABELS.values()),
        value_fn=lambda s: _CONTENT_LABELS[s.video.content],
        select_fn=lambda c, opt: c.async_set_video_mode(content=_LABEL_TO_CONTENT[opt]),
    ),
    GoveeH6097SelectDescription(
        key="music_effect",
        name="Music effect",
        icon="mdi:music-note",
        options=list(_MUSIC_LABELS.values()),
        value_fn=lambda s: _MUSIC_LABELS[s.music.effect],
        select_fn=lambda c, opt: c.async_set_music_mode(effect=_LABEL_TO_MUSIC[opt]),
    ),
    GoveeH6097SelectDescription(
        key="power_on_memory",
        name="Power-off memory",
        icon="mdi:memory",
        entity_category=EntityCategory.CONFIG,
        options=list(_POWER_MEMORY_LABELS.values()),
        value_fn=lambda s: _POWER_MEMORY_LABELS[s.power_on_memory],
        select_fn=lambda c, opt: c.async_set_power_memory(_LABEL_TO_POWER_MEMORY[opt]),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: GoveeH6097Coordinator = hass.data[DOMAIN][entry.entry_id]
    name: str = entry.data.get(CONF_NAME, "Govee H6097")
    entities: list[SelectEntity] = [
        GoveeH6097OperatingModeSelect(
            coordinator, entry, name, OPERATING_MODE_DESCRIPTION
        ),
        *(
            GoveeH6097Select(coordinator, entry, name, desc)
            for desc in SELECT_DESCRIPTIONS
        ),
    ]
    async_add_entities(entities)


class GoveeH6097Select(GoveeH6097Entity, SelectEntity):
    """Generic select entity backed by GoveeH6097SelectDescription."""

    entity_description: GoveeH6097SelectDescription

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
        description: GoveeH6097SelectDescription,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self.entity_description = description
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_{description.key}"

    @property
    def current_option(self) -> str:
        return self.entity_description.value_fn(self._coordinator.state)

    async def async_select_option(self, option: str) -> None:
        await self.entity_description.select_fn(self._coordinator, option)


class GoveeH6097OperatingModeSelect(GoveeH6097Select, RestoreEntity):
    """Operating mode selector with Media Art restart restoration & diagnostics."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            if last_state.state == _MODE_LABELS[OperatingMode.MEDIA_ART]:
                self._coordinator.restore_media_art_mode()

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
