"""State model and enums for the Govee TV Backlight 3 Lite (H6097).

Zero Home Assistant dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

# Verified from ColorPieceConfig.Config.N() -> e() -> 14 segments (goodsType=273)
NUM_SEGMENTS = 14


class OperatingMode(str, Enum):
    """Primary operating mode of the H6097."""

    COLOR = "color"
    VIDEO = "video"
    SCENE = "scene"
    MUSIC = "music"
    MEDIA_ART = "media_art"


class VideoArea(str, Enum):
    """Video Mode color sampling area (Part = per-segment, All = whole screen)."""

    PART = "part"
    ALL = "all"


class VideoContent(str, Enum):
    """Video Mode content preset."""

    MOVIE = "movie"
    GAME = "game"


class PowerOnMemory(str, Enum):
    """Power-off recovery behavior (ControllerOnOffMemory: 0x41 0x02 <mode>)."""

    RESTORE = "restore"
    TURN_ON = "turn_on"
    STAY_OFF = "stay_off"


POWER_MEMORY_TO_CODE: dict[PowerOnMemory, int] = {
    PowerOnMemory.RESTORE: 0,
    PowerOnMemory.TURN_ON: 1,
    PowerOnMemory.STAY_OFF: 2,
}

CODE_TO_POWER_MEMORY: dict[int, PowerOnMemory] = {
    v: k for k, v in POWER_MEMORY_TO_CODE.items()
}


class MusicEffect(str, Enum):
    """Built-in Music Mode effects from SubModeMusicV2."""

    RHYTHM = "rhythm"
    ENERGIC = "energic"
    ROLLING = "rolling"
    SPECTRUM = "spectrum"
    BEAT = "beat"
    TORCH = "torch"
    RAINBOW_CIRCLE = "rainbow_circle"


MUSIC_EFFECT_TO_CODE: dict[MusicEffect, int] = {
    MusicEffect.RHYTHM: 3,
    MusicEffect.ENERGIC: 5,
    MusicEffect.ROLLING: 8,
    MusicEffect.SPECTRUM: 9,
    MusicEffect.BEAT: 73,
    MusicEffect.TORCH: 80,
    MusicEffect.RAINBOW_CIRCLE: 81,
}

CODE_TO_MUSIC_EFFECT: dict[int, MusicEffect] = {
    v: k for k, v in MUSIC_EFFECT_TO_CODE.items()
}


@dataclass
class SegmentState:
    """State of a single LED segment (0..13)."""

    rgb: tuple[int, int, int] = (255, 255, 255)
    color_temp_kelvin: int | None = None
    brightness: int = 100  # Relative brightness 0..100 (0 = segment off)

    @property
    def is_on(self) -> bool:
        """Return True if segment relative brightness is above 0."""
        return self.brightness > 0


@dataclass
class SideRelativeBrightness:
    """Per-side relative brightness in Video Mode (0xAE 0x01, 1..100 each)."""

    left: int = 100
    top: int = 100
    right: int = 100
    bottom: int = 100


@dataclass
class BlankScreenConfig:
    """Blank screen detection settings (BlackScreenController: 0xA9 0x0A)."""

    enabled: bool = False
    mode: int = 2
    delay_seconds: int = 30
    threshold: int = 120


@dataclass
class VideoModeState:
    """Complete Video Mode configuration for H6097 (SubModeVideoH605CV1)."""

    area: VideoArea = VideoArea.PART
    content: VideoContent = VideoContent.MOVIE
    saturation: int = 50  # 1..100 (SubModeVideoH605CV1 byte 3)
    sound_effects: bool = False
    sound_sensitivity: int = 50  # 0..100 (SubModeVideoH605CV1 byte 6)
    whole_relative_brightness: int = 100  # 1..100 (0xA9 0x02)
    white_balance: int = 50  # 0..100 (0xA9 0x06)
    black_border_remove: bool = False  # (0xA9 0x0B)
    blank_screen: BlankScreenConfig = field(default_factory=BlankScreenConfig)
    side_brightness: SideRelativeBrightness = field(
        default_factory=SideRelativeBrightness
    )


@dataclass
class MusicModeState:
    """Music Mode configuration (SubModeMusicV2, 0x33 0x05 0x13)."""

    effect: MusicEffect = MusicEffect.ENERGIC
    sensitivity: int = 75  # 0..99
    dynamic: bool = True  # Only applies to RHYTHM
    auto_color: bool = True
    rgb: tuple[int, int, int] = (255, 0, 0)


@dataclass
class GoveeH6097State:
    """Full state snapshot of a single Govee H6097 device."""

    is_on: bool = False
    brightness: int = 100  # Global brightness 1..100
    mode: OperatingMode = OperatingMode.COLOR
    rgb: tuple[int, int, int] = (255, 255, 255)
    color_temp_kelvin: int | None = None
    scene_id: int | None = None
    gradual_transition: bool = True  # Smooth color transition (0xA3)
    power_on_memory: PowerOnMemory = PowerOnMemory.RESTORE  # 0x41 0x02 <0|1|2>
    segments: list[SegmentState] = field(
        default_factory=lambda: [SegmentState() for _ in range(NUM_SEGMENTS)]
    )
    video: VideoModeState = field(default_factory=VideoModeState)
    music: MusicModeState = field(default_factory=MusicModeState)


@dataclass
class StateUpdate:
    """Partial state delta parsed from an inbound BLE notification."""

    is_on: bool | None = None
    brightness: int | None = None
    mode: OperatingMode | None = None
    rgb: tuple[int, int, int] | None = None
    color_temp_kelvin: int | None = None
    scene_id: int | None = None
    gradual_transition: bool | None = None
    power_on_memory: PowerOnMemory | None = None

    # Video mode deltas
    video_area: VideoArea | None = None
    video_content: VideoContent | None = None
    video_saturation: int | None = None
    video_sound_effects: bool | None = None
    video_sound_sensitivity: int | None = None
    video_whole_relative_brightness: int | None = None
    video_white_balance: int | None = None
    video_black_border_remove: bool | None = None
    video_blank_screen: BlankScreenConfig | None = None
    video_side_brightness: SideRelativeBrightness | None = None

    # Music mode deltas
    music_effect: MusicEffect | None = None
    music_sensitivity: int | None = None
    music_dynamic: bool | None = None
    music_auto_color: bool | None = None
    music_rgb: tuple[int, int, int] | None = None
