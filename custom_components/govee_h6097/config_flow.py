"""Config flow and options flow for Govee TV Backlight 3 Lite (H6097)."""

from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)

from .const import (
    CONF_CONNECTION_MODE,
    CONF_ENABLE_SEGMENTS,
    CONF_MAC,
    CONF_MEDIA_ART_BOOST,
    CONF_MEDIA_ART_SPEED,
    CONF_MEDIA_ART_STYLE,
    CONF_MEDIA_ART_TRANSITION,
    CONF_MEDIA_PLAYER,
    CONNECTION_MODE_ON_DEMAND,
    CONNECTION_MODE_PERSISTENT,
    DOMAIN,
    ENABLE_SEGMENTS_DEFAULT,
    MEDIA_ART_BOOST_DEFAULT,
    MEDIA_ART_SPEED_DEFAULT,
    MEDIA_ART_STYLE_DEFAULT,
    MEDIA_ART_TRANSITION_DEFAULT,
)
from .govee.dynamic_scene import DynamicStyle
from .govee.scanner import friendly_name_from_advertisement, is_govee_device

_LOGGER = logging.getLogger(__name__)

_RE_MAC = re.compile(
    r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$"
    r"|^[0-9A-Fa-f]{8}-([0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}$"
)

_CONNECTION_MODE_OPTIONS = {
    CONNECTION_MODE_PERSISTENT: "Persistent (recommended)",
    CONNECTION_MODE_ON_DEMAND: "On-demand (lower radio usage)",
}

_MEDIA_ART_STYLE_OPTIONS = {
    DynamicStyle.AURORA.value: "Aurora (dreamy 2-layer blend)",
    DynamicStyle.FLOW.value: "Flow (smooth clockwise gradient)",
    DynamicStyle.WAVE.value: "Wave (bouncing color wave)",
    DynamicStyle.BREATHE.value: "Breathe (gentle fade cycle)",
    DynamicStyle.STATIC.value: "Static (14-segment gradient)",
}


def _validate_address(value: str) -> str:
    stripped = value.strip()
    if not _RE_MAC.match(stripped):
        raise vol.Invalid(
            "Invalid BLE address. Expected AA:BB:CC:DD:EE:FF or CoreBluetooth UUID."
        )
    return stripped


def _build_finish_schema(default_name: str) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=default_name): str,
            vol.Required(
                CONF_CONNECTION_MODE, default=CONNECTION_MODE_PERSISTENT
            ): vol.In(_CONNECTION_MODE_OPTIONS),
            vol.Required(CONF_ENABLE_SEGMENTS, default=ENABLE_SEGMENTS_DEFAULT): bool,
        }
    )


class GoveeH6097ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle config entry creation for Govee H6097."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GoveeH6097OptionsFlow:
        return GoveeH6097OptionsFlow(config_entry)

    def __init__(self) -> None:
        self._discovered_address: str | None = None
        self._discovered_name: str | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """Handle Bluetooth auto-discovery."""
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()

        service_uuids = list(discovery_info.service_uuids or [])
        if not is_govee_device(discovery_info.name, service_uuids):
            return self.async_abort(reason="not_govee_device")

        self._discovered_address = discovery_info.address
        self._discovered_name = friendly_name_from_advertisement(
            discovery_info.name, discovery_info.address
        )
        self.context["title_placeholders"] = {"name": self._discovered_name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._discovered_address is None:
            return self.async_abort(reason="device_address_unavailable")

        if user_input is not None:
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={
                    CONF_MAC: self._discovered_address,
                    CONF_NAME: user_input[CONF_NAME],
                    CONF_CONNECTION_MODE: user_input[CONF_CONNECTION_MODE],
                    CONF_ENABLE_SEGMENTS: user_input[CONF_ENABLE_SEGMENTS],
                },
            )

        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=_build_finish_schema(self._discovered_name or "Govee H6097"),
            description_placeholders={
                "address": self._discovered_address,
                "name": self._discovered_name or self._discovered_address,
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle manual setup (or selection from Bluetooth cache)."""
        errors: dict[str, str] = {}

        discovered: list[BluetoothServiceInfoBleak] = [
            info
            for info in async_discovered_service_info(self.hass, connectable=True)
            if is_govee_device(info.name, list(info.service_uuids or []))
        ]

        if user_input is not None:
            address = user_input.get(CONF_MAC, "").strip()
            try:
                address = _validate_address(address)
            except vol.Invalid:
                errors[CONF_MAC] = "invalid_address"
            else:
                await self.async_set_unique_id(address.upper())
                self._abort_if_unique_id_configured()

                name = user_input.get(CONF_NAME) or f"Govee H6097 {address[-5:]}"
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_MAC: address,
                        CONF_NAME: name,
                        CONF_CONNECTION_MODE: user_input[CONF_CONNECTION_MODE],
                        CONF_ENABLE_SEGMENTS: user_input[CONF_ENABLE_SEGMENTS],
                    },
                )

        if discovered:
            address_field: Any = vol.In(
                {
                    info.address: f"{info.name or info.address} ({info.address})"
                    for info in discovered
                }
            )
        else:
            address_field = str

        schema = vol.Schema(
            {
                vol.Required(CONF_MAC): address_field,
                vol.Optional(CONF_NAME, default="Govee H6097"): str,
                vol.Required(
                    CONF_CONNECTION_MODE, default=CONNECTION_MODE_PERSISTENT
                ): vol.In(_CONNECTION_MODE_OPTIONS),
                vol.Required(
                    CONF_ENABLE_SEGMENTS, default=ENABLE_SEGMENTS_DEFAULT
                ): bool,
            }
        )

        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


class GoveeH6097OptionsFlow(OptionsFlow):
    """Options flow for runtime connection mode & segment entity visibility."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            merged = {**self._config_entry.options, **user_input}
            if CONF_MEDIA_PLAYER not in user_input or not user_input.get(CONF_MEDIA_PLAYER):
                merged[CONF_MEDIA_PLAYER] = None
            merged[CONF_MEDIA_ART_SPEED] = int(
                merged.get(CONF_MEDIA_ART_SPEED, MEDIA_ART_SPEED_DEFAULT)
            )
            return self.async_create_entry(title="", data=merged)

        current_mode = self._config_entry.options.get(
            CONF_CONNECTION_MODE,
            self._config_entry.data.get(
                CONF_CONNECTION_MODE, CONNECTION_MODE_PERSISTENT
            ),
        )
        current_segments = self._config_entry.options.get(
            CONF_ENABLE_SEGMENTS,
            self._config_entry.data.get(CONF_ENABLE_SEGMENTS, ENABLE_SEGMENTS_DEFAULT),
        )
        current_media_player = self._config_entry.options.get(CONF_MEDIA_PLAYER)
        current_art_style = self._config_entry.options.get(
            CONF_MEDIA_ART_STYLE, MEDIA_ART_STYLE_DEFAULT
        )
        current_art_speed = self._config_entry.options.get(
            CONF_MEDIA_ART_SPEED, MEDIA_ART_SPEED_DEFAULT
        )
        current_art_boost = self._config_entry.options.get(
            CONF_MEDIA_ART_BOOST, MEDIA_ART_BOOST_DEFAULT
        )
        current_art_transition = self._config_entry.options.get(
            CONF_MEDIA_ART_TRANSITION, MEDIA_ART_TRANSITION_DEFAULT
        )

        schema_dict: dict[Any, Any] = {
            vol.Required(
                CONF_CONNECTION_MODE, default=current_mode
            ): vol.In(_CONNECTION_MODE_OPTIONS),
            vol.Required(
                CONF_ENABLE_SEGMENTS, default=current_segments
            ): bool,
            vol.Optional(
                CONF_MEDIA_PLAYER,
                description={"suggested_value": current_media_player},
            ): EntitySelector(EntitySelectorConfig(domain="media_player")),
            vol.Required(
                CONF_MEDIA_ART_STYLE, default=current_art_style
            ): vol.In(_MEDIA_ART_STYLE_OPTIONS),
            vol.Required(
                CONF_MEDIA_ART_SPEED, default=current_art_speed
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1, max=100, step=1, mode=NumberSelectorMode.SLIDER
                )
            ),
            vol.Required(
                CONF_MEDIA_ART_BOOST, default=current_art_boost
            ): bool,
            vol.Required(
                CONF_MEDIA_ART_TRANSITION, default=current_art_transition
            ): bool,
        }

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_dict),
        )
