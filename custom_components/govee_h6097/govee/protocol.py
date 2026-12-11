"""Govee TV Backlight 3 Lite (H6097) BLE command builders & notification parser.

All frame layouts are derived directly from Govee Home APK v7.3.15
(goodsType = 273 / H6097, 14 controllable segments).

Zero Home Assistant dependencies.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from .crypto import (
    COMM_KEY,
    PROTO_HANDSHAKE,
    PROTO_READ,
    PROTO_WRITE,
    make_govee_frame,
    parse_hs1_response,
    safe_decrypt,
)
from .kelvin import clamp_kelvin, kelvin_to_rgb
from .scenes import (
    MULTI_CMD_SCENE_RGBIC,
    PROTO_MULTI,
    SCENE_BY_ID,
    SCENE_CATALOG,
    SCENE_ID_TO_NAME,
    build_multi_packet_v1,
)
from .state import (
    CODE_TO_MUSIC_EFFECT,
    CODE_TO_POWER_MEMORY,
    MUSIC_EFFECT_TO_CODE,
    NUM_SEGMENTS,
    POWER_MEMORY_TO_CODE,
    BlankScreenConfig,
    MusicEffect,
    OperatingMode,
    PowerOnMemory,
    SideRelativeBrightness,
    StateUpdate,
    VideoArea,
    VideoContent,
)

_LOGGER = logging.getLogger(__name__)

# Command type constants
CMD_POWER = 0x01
CMD_BRIGHTNESS = 0x04
CMD_MODE = 0x05
CMD_KEEPALIVE = 0x36
CMD_POWER_MEMORY = 0x41
CMD_GRADUAL = 0xA3
CMD_VIDEO_PARAMS = 0xA9
CMD_SIDE_BRIGHTNESS = 0xAE

# Mode subcommand constants (under CMD_MODE = 0x05)
SUBMODE_VIDEO = 0x00
SUBMODE_SCENE = 0x04
SUBMODE_MUSIC = 0x13
SUBMODE_COLOR_V2 = 0x15

# Video params subcommand constants (under CMD_VIDEO_PARAMS = 0xA9)
VIDEO_PARAM_WHITE_BALANCE_RB = 0x00
VIDEO_PARAM_SENSITIVITY = 0x01
VIDEO_PARAM_WHOLE_BRIGHTNESS = 0x02
VIDEO_PARAM_WHITE_BALANCE_V1 = 0x06
VIDEO_PARAM_BLACK_SCREEN = 0x0A
VIDEO_PARAM_BLACK_BORDER = 0x0B
VIDEO_PARAM_SATURATION = 0x0E


# ═════════════════════════════════════════════════════════════════════════════
# Helpers
# ═════════════════════════════════════════════════════════════════════════════


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


def encode_segment_mask(
    segments: Iterable[int] | None = None,
    num_segments: int = NUM_SEGMENTS,
) -> bytes:
    """Encode 0-indexed segment indices into Govee's 2-byte LSB-first bitmask.

    Mirrors BleUtils.makeSelectedTwoBytes(posSet, z4=true, z7=false):
      - byte 0: segments 0..7  (bit i = segment i)
      - byte 1: segments 8..13 (bit i = segment 8 + i)
      - All 14 segments -> b"\\xff\\x3f"
    """
    if segments is None:
        mask = (1 << num_segments) - 1
    else:
        mask = 0
        for idx in segments:
            if not 0 <= idx < num_segments:
                raise ValueError(
                    f"Segment index {idx} out of range 0..{num_segments - 1}"
                )
            mask |= 1 << idx
    return bytes([mask & 0xFF, (mask >> 8) & 0xFF])


def decode_segment_mask(mask_lo: int, mask_hi: int, num_segments: int = NUM_SEGMENTS) -> list[int]:
    """Decode a 2-byte Govee segment bitmask into sorted 0-indexed segment indices."""
    mask = (mask_lo & 0xFF) | ((mask_hi & 0xFF) << 8)
    return [i for i in range(num_segments) if mask & (1 << i)]


# ═════════════════════════════════════════════════════════════════════════════
# Core command builders (0x33)
# ═════════════════════════════════════════════════════════════════════════════


def cmd_keepalive() -> bytes:
    """Build keepalive heartbeat frame (0xAA 0x36)."""
    return make_govee_frame(PROTO_READ, CMD_KEEPALIVE)


def cmd_power(on: bool) -> bytes:
    """Build master power frame (ControllerSwitch: 0x33 0x01)."""
    return make_govee_frame(PROTO_WRITE, CMD_POWER, bytes([0x01 if on else 0x00]))


def cmd_brightness(level: int) -> bytes:
    """Build global brightness frame (ControllerBrightness: 0x33 0x04, 1..100)."""
    val = _clamp(level, 1, 100)
    return make_govee_frame(PROTO_WRITE, CMD_BRIGHTNESS, bytes([val]))


def cmd_gradual(enabled: bool) -> bytes:
    """Build smooth/gradual color transition toggle (ControllerGradual4BleWifi: 0x33 0xA3)."""
    return make_govee_frame(PROTO_WRITE, CMD_GRADUAL, bytes([0x01 if enabled else 0x00]))


def cmd_power_memory(mode: PowerOnMemory) -> bytes:
    """Build 3-state power-off memory frame (ControllerOnOffMemory: 0x33 0x41 0x02 <mode>)."""
    return make_govee_frame(
        PROTO_WRITE, CMD_POWER_MEMORY, bytes([0x02, POWER_MEMORY_TO_CODE[mode]])
    )


# ═════════════════════════════════════════════════════════════════════════════
# Color V2 & Segment control (0x33 0x05 0x15)
# ═════════════════════════════════════════════════════════════════════════════


def cmd_color_rgb(
    r: int,
    g: int,
    b: int,
    segments: Iterable[int] | None = None,
) -> bytes:
    """Build Color V2 RGB frame for the whole strip or selected segments.

    Mirrors com.govee.base2light.pact.newdetail.config.fuc.color.Bytes.g():
      [0x15, 0x01, R, G, B, 0x00*5, mask_lo, mask_hi]
    """
    mask = encode_segment_mask(segments)
    payload = bytes(
        [
            SUBMODE_COLOR_V2,
            0x01,
            _clamp(r, 0, 255),
            _clamp(g, 0, 255),
            _clamp(b, 0, 255),
            0x00,
            0x00,
            0x00,
            0x00,
            0x00,
            mask[0],
            mask[1],
        ]
    )
    return make_govee_frame(PROTO_WRITE, CMD_MODE, payload)


def cmd_color_temp(
    kelvin: int,
    segments: Iterable[int] | None = None,
) -> bytes:
    """Build Color V2 Kelvin color-temperature frame (whole strip or per-segment).

    Mirrors Bytes.A() / Bytes.p() with colorTemType = 1 (H6097):
      [0x15, 0x01, 0xFF, 0xFF, 0xFF, K_hi, K_lo, approx_R, approx_G, approx_B, mask_lo, mask_hi]
    """
    k = clamp_kelvin(kelvin)
    ar, ag, ab = kelvin_to_rgb(k)
    mask = encode_segment_mask(segments)
    payload = bytes(
        [
            SUBMODE_COLOR_V2,
            0x01,
            0xFF,
            0xFF,
            0xFF,
            (k >> 8) & 0xFF,
            k & 0xFF,
            ar,
            ag,
            ab,
            mask[0],
            mask[1],
        ]
    )
    return make_govee_frame(PROTO_WRITE, CMD_MODE, payload)


def _split_all_segments_if_needed(
    segments: Iterable[int] | None,
) -> list[Iterable[int]]:
    """Split all-14-segment (0x3FFF) Color V2 writes into two halves.

    Live H6097 hardware testing confirmed that 0x33 0x05 0x15 0x01 works for
    any partial segment mask (e.g. 0-6, 7-13, 0-7, 0-12) but silently ignores
    a single packet with all 14 bits set (0xFF 0x3F). Splitting into 0-6 and
    7-13 (0x7F 0x00 + 0x80 0x3F) updates the entire strip reliably.
    """
    mask = encode_segment_mask(segments)
    if mask == b"\xff\x3f":
        return [range(0, 7), range(7, NUM_SEGMENTS)]
    return [range(NUM_SEGMENTS) if segments is None else list(segments)]


def cmd_color_rgb_frames(
    r: int,
    g: int,
    b: int,
    segments: Iterable[int] | None = None,
) -> list[bytes]:
    """Build Color V2 RGB frame(s), auto-splitting full-strip (0x3FFF) writes."""
    return [
        cmd_color_rgb(r, g, b, seg_chunk)
        for seg_chunk in _split_all_segments_if_needed(segments)
    ]


def cmd_color_temp_frames(
    kelvin: int,
    segments: Iterable[int] | None = None,
) -> list[bytes]:
    """Build Color V2 Kelvin frame(s), auto-splitting full-strip (0x3FFF) writes."""
    return [
        cmd_color_temp(kelvin, seg_chunk)
        for seg_chunk in _split_all_segments_if_needed(segments)
    ]


def cmd_segment_brightness(
    brightness: int,
    segments: Iterable[int] | None = None,
) -> bytes:
    """Build per-segment relative brightness frame by bitmask (Bytes.E).

    Payload: [0x15, 0x02, brightness (0..100), mask_lo, mask_hi]
    """
    val = _clamp(brightness, 0, 100)
    mask = encode_segment_mask(segments)
    payload = bytes([SUBMODE_COLOR_V2, 0x02, val, mask[0], mask[1]])
    return make_govee_frame(PROTO_WRITE, CMD_MODE, payload)


def cmd_all_segments_brightness(levels: Iterable[int]) -> bytes:
    """Build batch relative brightness frame for all 14 segments in one packet (Bytes.D).

    Payload: [0x15, 0x03, b0, b1, ..., b13]  (each 0..100)
    """
    vals = [_clamp(v, 0, 100) for v in levels][:NUM_SEGMENTS]
    if not vals:
        raise ValueError("levels must contain at least one brightness value")
    payload = bytes([SUBMODE_COLOR_V2, 0x03, *vals])
    return make_govee_frame(PROTO_WRITE, CMD_MODE, payload)


# ═════════════════════════════════════════════════════════════════════════════
# Video Mode (0x33 0x05 0x00) & Video Extensions (0x33 0xA9 / 0xAE)
# ═════════════════════════════════════════════════════════════════════════════


def cmd_video_mode(
    area: VideoArea = VideoArea.PART,
    content: VideoContent = VideoContent.MOVIE,
    saturation: int = 50,
    sound_effects: bool = False,
    sound_sensitivity: int = 50,
) -> bytes:
    """Build Video Mode frame matching H6097 live firmware (SubModeVideoH605CV1).

    Verified payload layout:
      [0x00, content (0=Movie, 1=Game), area (8=Part, 9=All),
       saturation (1..100), sound_effects (0|1), 0x02, sound_sensitivity (0..100)]
    """
    payload = bytes(
        [
            SUBMODE_VIDEO,
            0x00 if content == VideoContent.MOVIE else 0x01,
            0x08 if area == VideoArea.PART else 0x09,
            _clamp(saturation, 1, 100),
            0x01 if sound_effects else 0x00,
            0x02,
            _clamp(sound_sensitivity, 0, 100),
        ]
    )
    return make_govee_frame(PROTO_WRITE, CMD_MODE, payload)


def cmd_video_sensitivity(sensitivity: int) -> bytes:
    """Build Video Mode sensitivity frame (VideoSensitivityController: 0x33 0xA9 0x01)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes([VIDEO_PARAM_SENSITIVITY, 0x01, _clamp(sensitivity, 1, 100)]),
    )


def cmd_video_whole_brightness(brightness: int) -> bytes:
    """Build Video Mode whole relative brightness frame (0x33 0xA9 0x02)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes([VIDEO_PARAM_WHOLE_BRIGHTNESS, 0x01, _clamp(brightness, 1, 100)]),
    )


def cmd_white_balance(progress: int) -> bytes:
    """Build Video Mode White Balance V1 slider frame (0x33 0xA9 0x06, 0..100)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes([VIDEO_PARAM_WHITE_BALANCE_V1, 0x01, _clamp(progress, 0, 100)]),
    )


def cmd_white_balance_rb(auto: bool, r: int = 50, b: int = 50) -> bytes:
    """Build Video Mode White Balance R/B frame (0x33 0xA9 0x00)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes(
            [
                VIDEO_PARAM_WHITE_BALANCE_RB,
                0x03,
                0x00 if auto else 0x01,
                _clamp(r, 0, 100),
                _clamp(b, 0, 100),
            ]
        ),
    )


def cmd_black_screen(
    enabled: bool,
    mode: int = 2,
    delay_seconds: int = 30,
    threshold: int = 120,
) -> bytes:
    """Build Blank Screen Detection frame (BlackScreenController: 0x33 0xA9 0x0A)."""
    d = _clamp(delay_seconds, 0, 65535)
    t = _clamp(threshold, 0, 65535)
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes(
            [
                VIDEO_PARAM_BLACK_SCREEN,
                0x06,
                0x01 if enabled else 0x00,
                mode & 0xFF,
                d & 0xFF,
                (d >> 8) & 0xFF,
                t & 0xFF,
                (t >> 8) & 0xFF,
            ]
        ),
    )


def cmd_black_border_remove(enabled: bool) -> bytes:
    """Build Black Border Removal frame (BlackBorderRemoveController: 0x33 0xA9 0x0B)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes([VIDEO_PARAM_BLACK_BORDER, 0x01, 0x01 if enabled else 0x00]),
    )


def cmd_video_saturation(saturation: int) -> bytes:
    """Build Video Mode saturation frame (VideoSaturationController: 0x33 0xA9 0x0E)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_VIDEO_PARAMS,
        bytes([VIDEO_PARAM_SATURATION, 0x01, _clamp(saturation, 1, 100)]),
    )


def cmd_side_relative_brightness(
    left: int,
    top: int,
    right: int,
    bottom: int,
) -> bytes:
    """Build 4-side Video Mode relative brightness frame (RelativeBrightnessController: 0x33 0xAE)."""
    return make_govee_frame(
        PROTO_WRITE,
        CMD_SIDE_BRIGHTNESS,
        bytes(
            [
                0x01,
                0x04,
                _clamp(left, 1, 100),
                _clamp(top, 1, 100),
                _clamp(right, 1, 100),
                _clamp(bottom, 1, 100),
                0x00,
                0x00,
            ]
        ),
    )


# ═════════════════════════════════════════════════════════════════════════════
# Scenes (0x33 0x05 0x04) & Music Mode (0x33 0x05 0x13)
# ═════════════════════════════════════════════════════════════════════════════


def cmd_scene(scene_id: int) -> bytes:
    """Build Scene Mode activation frame (SubModeScenes: 0x33 0x05 0x04, LE uint16)."""
    sid = _clamp(scene_id, 0, 65535)
    payload = bytes([SUBMODE_SCENE, sid & 0xFF, (sid >> 8) & 0xFF])
    return make_govee_frame(PROTO_WRITE, CMD_MODE, payload)


def cmd_scene_frames(
    scene_id: int,
    effect_bytes: bytes | None = None,
    *,
    upload: bool = True,
    multi_cmd_type: int | None = None,
) -> list[bytes]:
    """Build the full frame sequence to activate a built-in or dynamic scene.

    Dynamic scenes require uploading their effect bytecode via 0xA3 multi-packet
    framing (`cmd_type = 0x01` for RGB scenes, `0x02` for RGBIC scenes)
    immediately before sending `0x33 0x05 0x04 <id_lo> <id_hi>`.
    """
    frames: list[bytes] = []
    if upload:
        raw_effect = effect_bytes
        cmd_type = multi_cmd_type if multi_cmd_type is not None else MULTI_CMD_SCENE_RGBIC
        if raw_effect is None and (defn := SCENE_BY_ID.get(scene_id)) is not None:
            raw_effect = defn.effect_bytes
            if multi_cmd_type is None:
                cmd_type = defn.multi_cmd_type
        if raw_effect:
            frames.extend(build_multi_packet_v1(PROTO_MULTI, cmd_type, raw_effect))
    frames.append(cmd_scene(scene_id))
    return frames


def cmd_music_mode(
    effect: MusicEffect = MusicEffect.ENERGIC,
    sensitivity: int = 75,
    dynamic: bool = True,
    auto_color: bool = True,
    rgb: tuple[int, int, int] = (255, 0, 0),
) -> bytes:
    """Build Music Mode V2 frame (SubModeMusicV2: 0x33 0x05 0x13)."""
    code = MUSIC_EFFECT_TO_CODE[effect]
    sens = _clamp(sensitivity, 0, 99)
    r, g, b = (_clamp(rgb[0], 0, 255), _clamp(rgb[1], 0, 255), _clamp(rgb[2], 0, 255))

    if code == 3:  # RHYTHM
        payload = bytearray(9)
        payload[0] = SUBMODE_MUSIC
        payload[1] = code
        payload[2] = sens
        payload[3] = 0x00 if dynamic else 0x01
        payload[4] = 0x00 if auto_color else 0x01
        if not auto_color:
            payload[5] = 0x11  # Both zones
            payload[6] = r
            payload[7] = g
            payload[8] = b
        return make_govee_frame(PROTO_WRITE, CMD_MODE, bytes(payload))

    if code in (5, 8, 9):  # ENERGIC, ROLLING, SPECTRUM
        payload = bytearray(8)
        payload[0] = SUBMODE_MUSIC
        payload[1] = code
        payload[2] = sens
        payload[3] = 0x00 if auto_color else 0x01
        if not auto_color:
            payload[4] = 0x11
            payload[5] = r
            payload[6] = g
            payload[7] = b
        return make_govee_frame(PROTO_WRITE, CMD_MODE, bytes(payload))

    # BEAT (73), TORCH (80), RAINBOW_CIRCLE (81)
    return make_govee_frame(
        PROTO_WRITE, CMD_MODE, bytes([SUBMODE_MUSIC, code, sens])
    )


# ═════════════════════════════════════════════════════════════════════════════
# Read / State Query frames (0xAA)
# ═════════════════════════════════════════════════════════════════════════════


def cmd_query_power() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_POWER)


def cmd_query_brightness() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_BRIGHTNESS)


def cmd_query_mode() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_MODE, bytes([0x01]))


def cmd_query_gradual() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_GRADUAL)


def cmd_query_power_memory() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_POWER_MEMORY)


def cmd_query_video_sensitivity() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_VIDEO_PARAMS, bytes([VIDEO_PARAM_SENSITIVITY]))


def cmd_query_video_whole_brightness() -> bytes:
    return make_govee_frame(
        PROTO_READ, CMD_VIDEO_PARAMS, bytes([VIDEO_PARAM_WHOLE_BRIGHTNESS])
    )


def cmd_query_white_balance() -> bytes:
    return make_govee_frame(
        PROTO_READ, CMD_VIDEO_PARAMS, bytes([VIDEO_PARAM_WHITE_BALANCE_V1])
    )


def cmd_query_black_screen() -> bytes:
    return make_govee_frame(
        PROTO_READ, CMD_VIDEO_PARAMS, bytes([VIDEO_PARAM_BLACK_SCREEN])
    )


def cmd_query_black_border_remove() -> bytes:
    return make_govee_frame(
        PROTO_READ, CMD_VIDEO_PARAMS, bytes([VIDEO_PARAM_BLACK_BORDER])
    )


def cmd_query_video_saturation() -> bytes:
    return make_govee_frame(
        PROTO_READ, CMD_VIDEO_PARAMS, bytes([VIDEO_PARAM_SATURATION])
    )


def cmd_query_side_relative_brightness() -> bytes:
    return make_govee_frame(PROTO_READ, CMD_SIDE_BRIGHTNESS, bytes([0x01]))


# ═════════════════════════════════════════════════════════════════════════════
# Notification parsing
# ═════════════════════════════════════════════════════════════════════════════


class NotificationType(str, Enum):
    """Category of an inbound BLE notification."""

    HS1_RESPONSE = "hs1_response"
    HS2_ECHO = "hs2_echo"
    HEARTBEAT = "heartbeat"
    STATE_UPDATE = "state_update"
    MULTI_ACK = "multi_ack"
    UNKNOWN = "unknown"


@dataclass
class ParsedNotification:
    """Decoded inbound BLE notification."""

    type: NotificationType
    raw: bytes
    plain: bytes | None = None
    session_key: bytes | None = None
    state_update: StateUpdate | None = None


def _parse_mode_payload(payload: bytes) -> StateUpdate | None:
    """Parse payload bytes [2..18] of a 0xAA 0x05 mode response."""
    if not payload:
        return None
    submode = payload[0]

    if submode == SUBMODE_VIDEO and len(payload) >= 7:
        # SubModeVideoH605CV1: [0x00, content(0=Movie,1=Game), area(8=Part,9=All),
        #                       saturation(1..100), sound_fx(0|1), 0x02, sound_sens(0..100)]
        return StateUpdate(
            mode=OperatingMode.VIDEO,
            video_content=VideoContent.MOVIE if payload[1] == 0 else VideoContent.GAME,
            video_area=VideoArea.ALL if payload[2] == 9 else VideoArea.PART,
            video_saturation=_clamp(payload[3], 1, 100),
            video_sound_effects=payload[4] == 1,
            video_sound_sensitivity=_clamp(payload[6], 0, 100),
        )

    if submode == SUBMODE_SCENE and len(payload) >= 3:
        scene_id = payload[1] | (payload[2] << 8)
        return StateUpdate(mode=OperatingMode.SCENE, scene_id=scene_id)

    if submode == SUBMODE_MUSIC and len(payload) >= 3:
        code = payload[1]
        effect = CODE_TO_MUSIC_EFFECT.get(code)
        sens = payload[2]
        if code == 3 and len(payload) >= 9:
            auto_color = payload[4] == 0
            rgb = None if auto_color else (payload[6], payload[7], payload[8])
            return StateUpdate(
                mode=OperatingMode.MUSIC,
                music_effect=effect,
                music_sensitivity=sens,
                music_dynamic=payload[3] == 0,
                music_auto_color=auto_color,
                music_rgb=rgb,
            )
        if code in (5, 8, 9) and len(payload) >= 8:
            auto_color = payload[3] == 0
            rgb = None if auto_color else (payload[5], payload[6], payload[7])
            return StateUpdate(
                mode=OperatingMode.MUSIC,
                music_effect=effect,
                music_sensitivity=sens,
                music_auto_color=auto_color,
                music_rgb=rgb,
            )
        return StateUpdate(
            mode=OperatingMode.MUSIC,
            music_effect=effect,
            music_sensitivity=sens,
        )

    if submode == SUBMODE_COLOR_V2 and len(payload) >= 7:
        if payload[1] == 0x01:
            r, g, b = payload[2], payload[3], payload[4]
            kelvin = (payload[5] << 8) | payload[6]
            if kelvin >= 1000:
                return StateUpdate(
                    mode=OperatingMode.COLOR,
                    color_temp_kelvin=clamp_kelvin(kelvin),
                )
            # H6097 returns 15 01 00 00 00 ... for multi-segment Color V2 mode;
            # do not clobber tracked RGB/Kelvin state with black (0, 0, 0).
            if (r, g, b) != (0, 0, 0):
                return StateUpdate(mode=OperatingMode.COLOR, rgb=(r, g, b))
        return StateUpdate(mode=OperatingMode.COLOR)

    return None


def _parse_video_param_payload(payload: bytes) -> StateUpdate | None:
    """Parse payload bytes [2..18] of a 0xAA 0xA9 video-params response."""
    if len(payload) < 3:
        return None
    sub = payload[0]
    val = payload[2]
    if sub == VIDEO_PARAM_WHOLE_BRIGHTNESS:
        return StateUpdate(video_whole_relative_brightness=_clamp(val, 1, 100))
    if sub == VIDEO_PARAM_WHITE_BALANCE_V1:
        return StateUpdate(video_white_balance=_clamp(val, 0, 100))
    if sub == VIDEO_PARAM_BLACK_SCREEN and len(payload) >= 8:
        return StateUpdate(
            video_blank_screen=BlankScreenConfig(
                enabled=payload[2] == 1,
                mode=payload[3],
                delay_seconds=payload[4] | (payload[5] << 8),
                threshold=payload[6] | (payload[7] << 8),
            )
        )
    if sub == VIDEO_PARAM_BLACK_BORDER:
        return StateUpdate(video_black_border_remove=val == 1)
    return None


def parse_notification(
    data: bytes,
    session_key: bytes | None = None,
) -> ParsedNotification:
    """Decrypt and decode an inbound 20-byte BLE notification."""
    if len(data) < 20:
        _LOGGER.debug("Notification too short (%d bytes), skipping", len(data))
        return ParsedNotification(type=NotificationType.UNKNOWN, raw=data)

    # Handshake frames are always encrypted with COMM_KEY
    try:
        plain_comm = safe_decrypt(data[:20], COMM_KEY)
    except ValueError:
        plain_comm = None

    if plain_comm and plain_comm[0] == PROTO_HANDSHAKE and plain_comm[1] == 0x01:
        sk = parse_hs1_response(data)
        return ParsedNotification(
            type=NotificationType.HS1_RESPONSE,
            raw=data,
            plain=plain_comm,
            session_key=sk,
        )

    if plain_comm and plain_comm[0] == PROTO_HANDSHAKE and plain_comm[1] == 0x02:
        return ParsedNotification(
            type=NotificationType.HS2_ECHO,
            raw=data,
            plain=plain_comm,
        )

    if session_key is None:
        return ParsedNotification(type=NotificationType.UNKNOWN, raw=data)

    try:
        plain = safe_decrypt(data[:20], session_key)
    except ValueError:
        return ParsedNotification(type=NotificationType.UNKNOWN, raw=data)

    proto = plain[0]
    cmd = plain[1]
    payload = plain[2:19]

    # Proactive keepalive heartbeat: H6097/H6099 zeroes out payload bytes, so do
    # NOT extract power state here.
    if proto == PROTO_READ and cmd == CMD_KEEPALIVE:
        return ParsedNotification(
            type=NotificationType.HEARTBEAT,
            raw=data,
            plain=plain,
            state_update=StateUpdate(),
        )

    # Explicit read responses (0xAA)
    if proto == PROTO_READ:
        update: StateUpdate | None = None
        if cmd == CMD_POWER:
            update = StateUpdate(is_on=payload[0] != 0)
        elif cmd == CMD_BRIGHTNESS:
            update = StateUpdate(brightness=_clamp(payload[0], 1, 100))
        elif cmd == CMD_MODE:
            update = _parse_mode_payload(payload)
        elif cmd == CMD_GRADUAL:
            update = StateUpdate(gradual_transition=payload[0] == 1)
        elif cmd == CMD_POWER_MEMORY:
            if payload[0] == 2:
                update = StateUpdate(
                    power_on_memory=CODE_TO_POWER_MEMORY.get(
                        payload[1], PowerOnMemory.RESTORE
                    )
                )
            else:
                update = StateUpdate(
                    power_on_memory=(
                        PowerOnMemory.RESTORE if payload[0] else PowerOnMemory.STAY_OFF
                    )
                )
        elif cmd == CMD_VIDEO_PARAMS:
            update = _parse_video_param_payload(payload)
        elif cmd == CMD_SIDE_BRIGHTNESS and payload[0] == 0x01 and len(payload) >= 6:
            update = StateUpdate(
                video_side_brightness=SideRelativeBrightness(
                    left=_clamp(payload[2], 1, 100),
                    top=_clamp(payload[3], 1, 100),
                    right=_clamp(payload[4], 1, 100),
                    bottom=_clamp(payload[5], 1, 100),
                )
            )
        return ParsedNotification(
            type=NotificationType.STATE_UPDATE,
            raw=data,
            plain=plain,
            state_update=update,
        )

    # Multi-packet upload ACK (0xA3 <cmdType> <status: 0=ok>)
    if proto == PROTO_MULTI:
        return ParsedNotification(
            type=NotificationType.MULTI_ACK,
            raw=data,
            plain=plain,
            state_update=None,
        )

    # Command write echoes (0x33) — acknowledged but power is not overridden from echoes
    if proto == PROTO_WRITE:
        return ParsedNotification(
            type=NotificationType.STATE_UPDATE,
            raw=data,
            plain=plain,
            state_update=None,
        )

    return ParsedNotification(type=NotificationType.UNKNOWN, raw=data, plain=plain)
