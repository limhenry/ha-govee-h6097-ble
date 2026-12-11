"""Light platform for Govee TV Backlight 3 Lite (H6097).

Exposes:
  - GoveeH6097MainLight: master power, global brightness (1–100%), RGB color,
    Kelvin color temperature (2000K–9000K), and built-in scene effects.
  - GoveeH6097SegmentLight (x14): per-segment RGB color, Kelvin color temp,
    and relative brightness (0–100%) following the HA RGBIC standard.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CONF_ENABLE_SEGMENTS,
    CONF_MAC,
    DOMAIN,
    ENABLE_SEGMENTS_DEFAULT,
    H6097_MAX_KELVIN,
    H6097_MIN_KELVIN,
    H6097_NUM_SEGMENTS,
)
from .coordinator import GoveeH6097Coordinator
from .entity import GoveeH6097Entity
from .govee.protocol import SCENE_CATALOG, SCENE_ID_TO_NAME
from .govee.state import OperatingMode

_LOGGER = logging.getLogger(__name__)

_SCENE_EFFECTS: list[str] = sorted(SCENE_CATALOG.keys())


def _ha_to_pct(brightness: int, *, min_val: int = 1) -> int:
    """Convert HA 0–255 brightness into Govee percentage."""
    if brightness <= 0:
        return 0
    return max(min_val, min(100, round(brightness * 100 / 255)))


def _pct_to_ha(pct: int) -> int:
    """Convert Govee 0–100 percentage into HA 0–255 brightness."""
    return max(0, min(255, round(pct * 255 / 100)))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up master light and optional 14 segment lights."""
    coordinator: GoveeH6097Coordinator = hass.data[DOMAIN][entry.entry_id]
    name: str = entry.data.get(CONF_NAME, "Govee H6097")

    entities: list[LightEntity] = [GoveeH6097MainLight(coordinator, entry, name)]

    enable_segments: bool = entry.options.get(
        CONF_ENABLE_SEGMENTS,
        entry.data.get(CONF_ENABLE_SEGMENTS, ENABLE_SEGMENTS_DEFAULT),
    )
    if enable_segments:
        for seg_idx in range(H6097_NUM_SEGMENTS):
            entities.append(GoveeH6097SegmentLight(coordinator, entry, name, seg_idx))

    async_add_entities(entities)


class GoveeH6097MainLight(GoveeH6097Entity, LightEntity, RestoreEntity):
    """Master light entity for Govee H6097 (power, brightness, RGB, Kelvin, scenes)."""

    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_min_color_temp_kelvin = H6097_MIN_KELVIN
    _attr_max_color_temp_kelvin = H6097_MAX_KELVIN
    _attr_effect_list = _SCENE_EFFECTS

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self._attr_unique_id = entry.data[CONF_MAC]
        self._attr_name = None  # Uses device name directly

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            self._coordinator.state.is_on = last_state.state == STATE_ON
            attrs = last_state.attributes
            if (b := attrs.get(ATTR_BRIGHTNESS)) is not None:
                self._coordinator.state.brightness = _ha_to_pct(int(b), min_val=1)
            if (rgb := attrs.get(ATTR_RGB_COLOR)) is not None and len(rgb) == 3:
                self._coordinator.state.rgb = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
            if (k := attrs.get(ATTR_COLOR_TEMP_KELVIN)) is not None:
                self._coordinator.state.color_temp_kelvin = int(k)
            if (eff := attrs.get(ATTR_EFFECT)) in SCENE_CATALOG:
                self._coordinator.state.scene_id = SCENE_CATALOG[eff]
                self._coordinator.state.mode = OperatingMode.SCENE

    @property
    def is_on(self) -> bool:
        return self._coordinator.state.is_on

    @property
    def brightness(self) -> int:
        return _pct_to_ha(self._coordinator.state.brightness)

    @property
    def color_mode(self) -> ColorMode:
        if self._coordinator.state.color_temp_kelvin is not None:
            return ColorMode.COLOR_TEMP
        return ColorMode.RGB

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        if self.color_mode == ColorMode.COLOR_TEMP:
            return None
        return self._coordinator.state.rgb

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._coordinator.state.color_temp_kelvin

    @property
    def effect(self) -> str | None:
        if self._coordinator.state.mode != OperatingMode.SCENE:
            return None
        sid = self._coordinator.state.scene_id
        return SCENE_ID_TO_NAME.get(sid) if sid is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self._coordinator.state.is_on or not kwargs:
            await self._coordinator.async_set_power(True)

        if ATTR_BRIGHTNESS in kwargs:
            await self._coordinator.async_set_brightness(
                _ha_to_pct(int(kwargs[ATTR_BRIGHTNESS]), min_val=1)
            )

        if ATTR_EFFECT in kwargs:
            effect_name = kwargs[ATTR_EFFECT]
            if effect_name in SCENE_CATALOG:
                await self._coordinator.async_set_scene(SCENE_CATALOG[effect_name])
            else:
                _LOGGER.warning("Unknown Govee H6097 effect: %s", effect_name)
        elif ATTR_RGB_COLOR in kwargs:
            r, g, b = kwargs[ATTR_RGB_COLOR]
            await self._coordinator.async_set_rgb(int(r), int(g), int(b))
        elif ATTR_COLOR_TEMP_KELVIN in kwargs:
            await self._coordinator.async_set_color_temp(
                int(kwargs[ATTR_COLOR_TEMP_KELVIN])
            )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_power(False)


class GoveeH6097SegmentLight(GoveeH6097Entity, LightEntity, RestoreEntity):
    """Individual segment light entity (Segment 1..14) for Govee H6097."""

    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}
    _attr_min_color_temp_kelvin = H6097_MIN_KELVIN
    _attr_max_color_temp_kelvin = H6097_MAX_KELVIN
    _attr_icon = "mdi:led-strip-variant"

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
        segment_index: int,
    ) -> None:
        super().__init__(coordinator, entry, friendly_name)
        self._seg_idx = segment_index
        self._last_nonzero_brightness = 100
        self._attr_unique_id = f"{entry.data[CONF_MAC]}_segment_{segment_index + 1}"
        self._attr_name = f"Segment {segment_index + 1}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            seg = self._coordinator.state.segments[self._seg_idx]
            attrs = last_state.attributes
            if (b := attrs.get(ATTR_BRIGHTNESS)) is not None:
                pct = _ha_to_pct(int(b), min_val=0)
                seg.brightness = pct if last_state.state == STATE_ON else 0
                if pct > 0:
                    self._last_nonzero_brightness = pct
            elif last_state.state != STATE_ON:
                seg.brightness = 0
            if (rgb := attrs.get(ATTR_RGB_COLOR)) is not None and len(rgb) == 3:
                seg.rgb = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
            if (k := attrs.get(ATTR_COLOR_TEMP_KELVIN)) is not None:
                seg.color_temp_kelvin = int(k)

    @property
    def is_on(self) -> bool:
        s = self._coordinator.state
        return s.is_on and s.segments[self._seg_idx].is_on

    @property
    def brightness(self) -> int:
        return _pct_to_ha(self._coordinator.state.segments[self._seg_idx].brightness)

    @property
    def color_mode(self) -> ColorMode:
        if self._coordinator.state.segments[self._seg_idx].color_temp_kelvin is not None:
            return ColorMode.COLOR_TEMP
        return ColorMode.RGB

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        if self.color_mode == ColorMode.COLOR_TEMP:
            return None
        return self._coordinator.state.segments[self._seg_idx].rgb

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._coordinator.state.segments[self._seg_idx].color_temp_kelvin

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self._coordinator.state.is_on:
            await self._coordinator.async_set_power(True)

        seg = self._coordinator.state.segments[self._seg_idx]
        if ATTR_BRIGHTNESS in kwargs:
            pct = _ha_to_pct(int(kwargs[ATTR_BRIGHTNESS]), min_val=1)
            self._last_nonzero_brightness = pct
            await self._coordinator.async_set_segment_brightness([self._seg_idx], pct)
        elif seg.brightness == 0:
            await self._coordinator.async_set_segment_brightness(
                [self._seg_idx], self._last_nonzero_brightness
            )

        if ATTR_RGB_COLOR in kwargs:
            r, g, b = kwargs[ATTR_RGB_COLOR]
            await self._coordinator.async_set_segment_rgb(
                [self._seg_idx], int(r), int(g), int(b)
            )
        elif ATTR_COLOR_TEMP_KELVIN in kwargs:
            await self._coordinator.async_set_segment_color_temp(
                [self._seg_idx], int(kwargs[ATTR_COLOR_TEMP_KELVIN])
            )
        elif not kwargs:
            # Re-apply current segment color when simply turning the segment on
            if seg.color_temp_kelvin is not None:
                await self._coordinator.async_set_segment_color_temp(
                    [self._seg_idx], seg.color_temp_kelvin
                )
            else:
                await self._coordinator.async_set_segment_rgb([self._seg_idx], *seg.rgb)

    async def async_turn_off(self, **kwargs: Any) -> None:
        seg = self._coordinator.state.segments[self._seg_idx]
        if seg.brightness > 0:
            self._last_nonzero_brightness = seg.brightness
        await self._coordinator.async_set_segment_brightness([self._seg_idx], 0)
