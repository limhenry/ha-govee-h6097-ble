"""Govee TV Backlight 3 Lite (H6097) – Home Assistant integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .const import (
    CONF_CONNECTION_MODE,
    CONF_ENABLE_SEGMENTS,
    CONF_MAC,
    CONF_MEDIA_ART_BOOST,
    CONF_MEDIA_ART_SPEED,
    CONF_MEDIA_ART_STYLE,
    CONF_MEDIA_ART_SYNC,
    CONF_MEDIA_ART_TRANSITION,
    CONF_MEDIA_PLAYER,
    CONNECTION_MODE_DEFAULT,
    DOMAIN,
    ENABLE_SEGMENTS_DEFAULT,
    H6097_MAX_KELVIN,
    H6097_MIN_KELVIN,
    H6097_NUM_SEGMENTS,
    MEDIA_ART_BOOST_DEFAULT,
    MEDIA_ART_SPEED_DEFAULT,
    MEDIA_ART_STYLE_DEFAULT,
    MEDIA_ART_SYNC_DEFAULT,
    MEDIA_ART_TRANSITION_DEFAULT,
    PLATFORMS,
    SERVICE_SET_SEGMENTS,
    SERVICE_SYNC_MEDIA_ART,
)
from .coordinator import GoveeH6097Coordinator
from .govee.dynamic_scene import DynamicStyle

_LOGGER = logging.getLogger(__name__)

SERVICE_SET_SEGMENTS_SCHEMA = vol.Schema(
    {
        vol.Optional("device_id"): cv.string,
        vol.Required("segments"): vol.All(
            cv.ensure_list,
            [vol.All(vol.Coerce(int), vol.Range(min=1, max=H6097_NUM_SEGMENTS))],
        ),
        vol.Optional("rgb_color"): vol.All(
            vol.ExactSequence((vol.Coerce(int), vol.Coerce(int), vol.Coerce(int))),
        ),
        vol.Optional("color_temp_kelvin"): vol.All(
            vol.Coerce(int), vol.Range(min=H6097_MIN_KELVIN, max=H6097_MAX_KELVIN)
        ),
        vol.Optional("brightness_pct"): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
    }
)

SERVICE_SYNC_MEDIA_ART_SCHEMA = vol.Schema(
    {
        vol.Optional("device_id"): cv.string,
        vol.Optional("media_player"): cv.entity_id,
        vol.Optional("colors"): [
            vol.ExactSequence((vol.Coerce(int), vol.Coerce(int), vol.Coerce(int)))
        ],
        vol.Optional("style"): vol.In([s.value for s in DynamicStyle]),
        vol.Optional("speed"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
        vol.Optional("color_boost"): cv.boolean,
        vol.Optional("transition"): cv.boolean,
        vol.Optional("num_colors", default=5): vol.All(
            vol.Coerce(int), vol.Range(min=2, max=8)
        ),
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Govee H6097 from a config entry."""
    address: str = entry.data[CONF_MAC]
    connection_mode: str = entry.options.get(
        CONF_CONNECTION_MODE,
        entry.data.get(CONF_CONNECTION_MODE, CONNECTION_MODE_DEFAULT),
    )

    coordinator = GoveeH6097Coordinator(
        hass=hass,
        address=address,
        connection_mode=connection_mode,
        media_player_entity_id=entry.options.get(CONF_MEDIA_PLAYER),
        media_art_style=entry.options.get(CONF_MEDIA_ART_STYLE, MEDIA_ART_STYLE_DEFAULT),
        media_art_speed=entry.options.get(CONF_MEDIA_ART_SPEED, MEDIA_ART_SPEED_DEFAULT),
        media_art_sync_enabled=entry.options.get(
            CONF_MEDIA_ART_SYNC, MEDIA_ART_SYNC_DEFAULT
        ),
        media_art_color_boost=entry.options.get(
            CONF_MEDIA_ART_BOOST, MEDIA_ART_BOOST_DEFAULT
        ),
        media_art_transition=entry.options.get(
            CONF_MEDIA_ART_TRANSITION, MEDIA_ART_TRANSITION_DEFAULT
        ),
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await coordinator.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    _async_register_services(hass)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options updates (live connection mode switch, reload if segment toggle changed)."""
    coordinator: GoveeH6097Coordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    if coordinator is None:
        return

    new_mode = entry.options.get(CONF_CONNECTION_MODE)
    if new_mode and new_mode != coordinator.connection_mode:
        await coordinator.async_set_connection_mode(new_mode)

    await coordinator.async_configure_media_art(
        entity_id=entry.options.get(CONF_MEDIA_PLAYER),
        style=entry.options.get(CONF_MEDIA_ART_STYLE, MEDIA_ART_STYLE_DEFAULT),
        speed=entry.options.get(CONF_MEDIA_ART_SPEED, MEDIA_ART_SPEED_DEFAULT),
        color_boost=entry.options.get(CONF_MEDIA_ART_BOOST, MEDIA_ART_BOOST_DEFAULT),
        transition=entry.options.get(
            CONF_MEDIA_ART_TRANSITION, MEDIA_ART_TRANSITION_DEFAULT
        ),
    )

    # If enable_segments option changed, reload entry to add/remove segment entities
    prev_seg = entry.data.get(CONF_ENABLE_SEGMENTS, ENABLE_SEGMENTS_DEFAULT)
    new_seg = entry.options.get(CONF_ENABLE_SEGMENTS, prev_seg)
    if new_seg != prev_seg:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_ENABLE_SEGMENTS: new_seg}
        )
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator: GoveeH6097Coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_stop()
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, SERVICE_SET_SEGMENTS)
            hass.services.async_remove(DOMAIN, SERVICE_SYNC_MEDIA_ART)
    return unload_ok


def _resolve_coordinators(
    hass: HomeAssistant, device_id: str | None
) -> list[GoveeH6097Coordinator]:
    coordinators: dict[str, GoveeH6097Coordinator] = hass.data.get(DOMAIN, {})
    if not device_id:
        return list(coordinators.values())
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(device_id)
    if device is None:
        return []
    return [
        coordinators[eid]
        for eid in device.config_entries
        if eid in coordinators
    ]


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SET_SEGMENTS):
        return

    async def _handle_set_segments(call: ServiceCall) -> None:
        data: dict[str, Any] = call.data
        # Service accepts 1-based segment numbers (1..14) for user friendliness
        zero_based = [idx - 1 for idx in data["segments"]]
        targets = _resolve_coordinators(hass, data.get("device_id"))
        for coord in targets:
            if not coord.state.is_on:
                await coord.async_set_power(True)
            if "rgb_color" in data:
                r, g, b = data["rgb_color"]
                await coord.async_set_segment_rgb(zero_based, r, g, b)
            elif "color_temp_kelvin" in data:
                await coord.async_set_segment_color_temp(
                    zero_based, data["color_temp_kelvin"]
                )
            if "brightness_pct" in data:
                await coord.async_set_segment_brightness(
                    zero_based, data["brightness_pct"]
                )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SEGMENTS,
        _handle_set_segments,
        schema=SERVICE_SET_SEGMENTS_SCHEMA,
    )

    async def _handle_sync_media_art(call: ServiceCall) -> None:
        data: dict[str, Any] = call.data
        targets = _resolve_coordinators(hass, data.get("device_id"))
        style = DynamicStyle(data["style"]) if "style" in data else None
        speed = data.get("speed")
        color_boost = data.get("color_boost")
        transition = data.get("transition")
        custom_colors = data.get("colors")
        media_player = data.get("media_player")
        num_colors = int(data.get("num_colors", 5))

        for coord in targets:
            if custom_colors:
                if not coord.state.is_on:
                    await coord.async_set_power(True)
                rgb_list = [(int(c[0]), int(c[1]), int(c[2])) for c in custom_colors]
                await coord.async_set_dynamic_palette(
                    rgb_list,
                    style=style,
                    speed=speed,
                    color_boost=color_boost,
                    transition=transition,
                )
            else:
                await coord.async_sync_from_media_player(
                    media_player,
                    style=style,
                    speed=speed,
                    color_boost=color_boost,
                    transition=transition,
                    num_colors=num_colors,
                    force=True,
                    power_on_if_off=True,
                )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_MEDIA_ART,
        _handle_sync_media_art,
        schema=SERVICE_SYNC_MEDIA_ART_SCHEMA,
    )
