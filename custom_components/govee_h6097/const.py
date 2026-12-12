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
CONF_MEDIA_PLAYER = "media_player"
CONF_MEDIA_ART_STYLE = "media_art_style"
CONF_MEDIA_ART_SPEED = "media_art_speed"
CONF_MEDIA_ART_SYNC = "media_art_sync"
CONF_MEDIA_ART_BOOST = "media_art_color_boost"
CONF_MEDIA_ART_TRANSITION = "media_art_transition"

CONNECTION_MODE_PERSISTENT = "persistent"
CONNECTION_MODE_ON_DEMAND = "on_demand"
CONNECTION_MODE_DEFAULT = CONNECTION_MODE_PERSISTENT
ENABLE_SEGMENTS_DEFAULT = True
MEDIA_ART_STYLE_DEFAULT = "aurora"
MEDIA_ART_SPEED_DEFAULT = 50
MEDIA_ART_SYNC_DEFAULT = False
MEDIA_ART_BOOST_DEFAULT = False
MEDIA_ART_TRANSITION_DEFAULT = True

# HA platforms
PLATFORMS: list[str] = ["light", "select", "number", "switch"]

# Service names
SERVICE_SET_SEGMENTS = "set_segments"
SERVICE_SYNC_MEDIA_ART = "sync_media_art"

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
