"""Diagnostics support for Govee TV Backlight 3 Lite (H6097)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_MAC, DOMAIN
from .coordinator import GoveeH6097Coordinator

_TO_REDACT: set[str] = {CONF_MAC}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics snapshot for a Govee H6097 config entry."""
    coordinator: GoveeH6097Coordinator = hass.data[DOMAIN][entry.entry_id]
    return async_redact_data(
        {
            "entry_data": dict(entry.data),
            "entry_options": dict(entry.options),
            "connection": {
                "mode": coordinator.connection_mode,
                "available": coordinator.available,
                "is_connected": coordinator.is_connected,
                "has_session_key": coordinator.has_session_key,
                "reconnect_attempt": coordinator.reconnect_attempt,
            },
            "state": asdict(coordinator.state),
        },
        _TO_REDACT,
    )
