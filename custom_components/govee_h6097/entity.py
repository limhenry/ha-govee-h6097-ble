"""Shared base entity for Govee H6097 Home Assistant entities."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_MAC, DOMAIN, MANUFACTURER, MODEL
from .coordinator import GoveeH6097Coordinator


class GoveeH6097Entity(Entity):
    """Base entity attached to a GoveeH6097Coordinator."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        coordinator: GoveeH6097Coordinator,
        entry: ConfigEntry,
        friendly_name: str,
    ) -> None:
        self._coordinator = coordinator
        self._entry = entry
        self._friendly_name = friendly_name
        self._remove_callback: Callable[[], None] | None = None

    @property
    def available(self) -> bool:
        return self._coordinator.available

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.data[CONF_MAC])},
            name=self._friendly_name,
            manufacturer=MANUFACTURER,
            model=MODEL,
        )

    async def async_added_to_hass(self) -> None:
        self._remove_callback = self._coordinator.register_update_callback(
            self.async_write_ha_state
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._remove_callback is not None:
            self._remove_callback()
            self._remove_callback = None
