"""Constants for the Govee TV Backlight 3 Lite (H6097) integration."""

from __future__ import annotations

from .govee.crypto import NOTIFY_UUID, SERVICE_UUID, WRITE_UUID
from .govee.kelvin import MAX_KELVIN, MIN_KELVIN
from .govee.state import NUM_SEGMENTS

# Integration identity
DOMAIN = "govee_h6097"
MANUFACTURER = "Govee"
MODEL = "H6097"
MODEL_DISPLAY_NAME = "Govee TV Backlight 3 Lite (H6097)"

# Hardware geometry (from APK v7.3.15 ColorPieceConfig + categories.json)
H6097_GOODS_TYPE = 273
H6097_IC_COUNT = 24
H6097_NUM_SEGMENTS = NUM_SEGMENTS  # 14 segments (0..13)
H6097_MIN_KELVIN = MIN_KELVIN  # 2000 K
H6097_MAX_KELVIN = MAX_KELVIN  # 9000 K

# Config entry / options keys
CONF_MAC = "mac"
CONF_CONNECTION_MODE = "connection_mode"
CONF_ENABLE_SEGMENTS = "enable_segments"

CONNECTION_MODE_PERSISTENT = "persistent"
CONNECTION_MODE_ON_DEMAND = "on_demand"
CONNECTION_MODE_DEFAULT = CONNECTION_MODE_PERSISTENT
ENABLE_SEGMENTS_DEFAULT = True

# HA platforms
PLATFORMS: list[str] = ["light", "select", "number", "switch"]

# Service names
SERVICE_SET_SEGMENTS = "set_segments"

# BLE GATT UUIDs
GOVEE_SERVICE_UUID = SERVICE_UUID
GOVEE_WRITE_UUID = WRITE_UUID
GOVEE_NOTIFY_UUID = NOTIFY_UUID

# Timing parameters (seconds)
HEARTBEAT_INTERVAL = 8
RECONNECT_INTERVAL = 5
MAX_RECONNECT_INTERVAL = 600
HANDSHAKE_TIMEOUT = 6.0
ON_DEMAND_IDLE_TIMEOUT = 2.5
COMMAND_PACING_DELAY = 0.06
