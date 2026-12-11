"""BLE device detection helpers for Govee TV Backlight 3 Lite (H6097).

Zero Home Assistant dependencies so it can be unit-tested standalone.
"""

from __future__ import annotations

from dataclasses import dataclass

from .crypto import SERVICE_UUID

GOVEE_LOCAL_NAME_PREFIXES: tuple[str, ...] = ("GVH", "Govee", "govee", "ihoment")
H6097_MODEL_HINTS: tuple[str, ...] = ("H6097",)


@dataclass
class DiscoveredGoveeDevice:
    """Summary of a discovered Govee BLE advertisement."""

    address: str
    local_name: str
    is_h6097: bool
    rssi: int = 0


def is_govee_device(local_name: str | None, service_uuids: list[str] | None) -> bool:
    """Return True if advertisement looks like a Govee BLE light."""
    if local_name:
        lname = local_name.strip()
        for prefix in GOVEE_LOCAL_NAME_PREFIXES:
            if lname.startswith(prefix):
                return True
    if service_uuids:
        normalised = {u.lower() for u in service_uuids}
        if SERVICE_UUID.lower() in normalised:
            return True
    return False


def is_h6097_name(local_name: str | None) -> bool:
    """Return True if local_name explicitly contains H6097."""
    if not local_name:
        return False
    upper = local_name.upper()
    return any(hint in upper for hint in H6097_MODEL_HINTS)


def device_info_from_advertisement(
    address: str,
    local_name: str | None,
    service_uuids: list[str] | None,
    rssi: int = 0,
) -> DiscoveredGoveeDevice | None:
    """Build DiscoveredGoveeDevice if advertisement matches Govee."""
    if not is_govee_device(local_name, service_uuids):
        return None
    return DiscoveredGoveeDevice(
        address=address,
        local_name=local_name or "",
        is_h6097=is_h6097_name(local_name),
        rssi=rssi,
    )


def friendly_name_from_advertisement(local_name: str | None, address: str) -> str:
    """Derive a human-readable default display name."""
    if local_name and local_name.strip():
        return local_name.strip()
    short_addr = address.replace(":", "").replace("-", "")[-6:].upper()
    return f"Govee H6097 {short_addr}"
