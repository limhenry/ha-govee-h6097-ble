"""Custom ParamsV2 RGBIC dynamic scene bytecode builder for Govee H6097.

Mirrors com.govee.base2light.ac.diy.v2.ParamsV2.RgbICEffect.k() from APK v7.3.15
and builds proven 1- and 2-layer dynamic scene bytecodes (compatible with 0xA3
multi-packet upload + 0x33 0x05 0x04 activation) from arbitrary RGB palettes.
"""

from __future__ import annotations

from enum import Enum
from typing import Sequence

from .protocol import cmd_scene_frames
from .scenes import MULTI_CMD_SCENE_RGBIC

# Scene ID reserved by Govee's ScenesOp.parseShareEffect() for custom RGBIC DIY
# payloads uploaded via MultiNewScenesControllerV2 (0xA3 cmd=0x02).
CUSTOM_DYNAMIC_SCENE_ID = 401


class DynamicStyle(str, Enum):
    """Animation style for custom / album-art dynamic palettes."""

    AURORA = "aurora"
    FLOW = "flow"
    WAVE = "wave"
    BREATHE = "breathe"
    STATIC = "static"


def _clamp_byte(val: int) -> int:
    return max(0, min(255, int(val)))


def _speed_pct_to_byte(speed_pct: int, lo: int = 232, hi: int = 254) -> int:
    """Map user-friendly 1..100 speed into Govee's non-linear tick speed byte."""
    pct = max(1, min(100, int(speed_pct)))
    return lo + round((pct - 1) * (hi - lo) / 99)


def _normalize_colors(
    colors: Sequence[tuple[int, int, int]],
    *,
    min_colors: int = 2,
    max_colors: int = 8,
) -> list[tuple[int, int, int]]:
    cleaned = [
        (_clamp_byte(c[0]), _clamp_byte(c[1]), _clamp_byte(c[2]))
        for c in colors[:max_colors]
    ]
    if not cleaned:
        cleaned = [(0, 180, 255), (180, 0, 255)]
    while len(cleaned) < min_colors:
        cleaned.append(cleaned[-1])
    return cleaned


def encode_rgbic_layer(
    *,
    area_byte: int = 0x00,
    ic_mode: int = 0,
    ic_param: tuple[int, int] = (0, 2),
    brightness_type: int = 0x00,
    brightness_effects: Sequence[tuple[int, int, int, int, int, int]] = (
        (255, 255, 0, 0, 0, 0),
    ),
    color_ic_byte: int = 0x03,
    color_speed: int = 250,
    color_duration: int = 20,
    colors: Sequence[tuple[int, int, int]] = ((0, 200, 255), (180, 0, 255)),
    in_area_move: tuple[int, int, int] = (0x10, 0x01, 248),
    area_move: tuple[int, int, int, int] = (0x00, 0x00, 0x00, 0x00),
) -> bytes:
    """Serialize one ParamsV2.RgbICEffect layer (exact match to RgbICEffect.k())."""
    body = bytearray()
    body.append(_clamp_byte(area_byte))
    body.append(_clamp_byte(ic_mode))
    body.append(_clamp_byte(ic_param[0]))
    body.append(_clamp_byte(ic_param[1]))

    # Brightness block
    body.append(_clamp_byte(brightness_type))
    body.append(_clamp_byte(len(brightness_effects)))
    for eff in brightness_effects:
        body.extend(_clamp_byte(x) for x in eff)

    # Color block
    body.append(_clamp_byte(color_ic_byte))
    body.append(_clamp_byte(color_speed))
    body.append(_clamp_byte(color_duration))
    body.append(_clamp_byte(len(colors)))
    for r, g, b in colors:
        body.extend((_clamp_byte(r), _clamp_byte(g), _clamp_byte(b)))

    # InAreaMoveEffect (3 bytes) + AreaMoveEffect (4 bytes)
    body.extend(_clamp_byte(x) for x in in_area_move)
    body.extend(_clamp_byte(x) for x in area_move)

    return bytes([len(body)]) + bytes(body)


def build_dynamic_scene_payload(
    colors: Sequence[tuple[int, int, int]],
    style: DynamicStyle = DynamicStyle.AURORA,
    speed: int = 50,
) -> bytes:
    """Build a complete ParamsV2 RGBIC bytecode payload for an arbitrary palette.

    Parameters mirror proven live H6097 scenes (`Aurora-A` 215, `Wave-A` 227,
    `Flow-A` 2019).
    """
    palette = _normalize_colors(colors, min_colors=2, max_colors=8)

    if style == DynamicStyle.FLOW:
        # Based on H6097 Flow-B (id=2284): continuous sub-pixel RGB flow across
        # all 24 ICs (color_ic_byte=0x01, in_area_move disabled -> zero stepping)
        color_spd = _speed_pct_to_byte(speed, lo=210, hi=254)
        layer = encode_rgbic_layer(
            area_byte=0x00,
            ic_mode=0,
            ic_param=(0, 1),
            brightness_type=0x00,
            brightness_effects=((255, 255, 1, 1, 255, 255),),
            color_ic_byte=0x01,
            color_speed=color_spd,
            color_duration=1,
            colors=palette,
            in_area_move=(0x00, 0x00, 0x7F),
            area_move=(0x00, 0x00, 0x7F, 0x01),
        )
        return bytes([1]) + layer

    if style == DynamicStyle.WAVE:
        # Based on H6097 Flow-A (id=2019): smooth multi-zone color wave with
        # gentle brightness swell and zero discrete pixel stepping
        b_spd = _speed_pct_to_byte(speed, lo=215, hi=254)
        color_spd = _speed_pct_to_byte(speed, lo=215, hi=254)
        layer = encode_rgbic_layer(
            area_byte=0x00,
            ic_mode=1,
            ic_param=(0, 50),
            brightness_type=0x02,
            brightness_effects=((255, 70, 0, b_spd, 40, 20),),
            color_ic_byte=0x01,
            color_speed=color_spd,
            color_duration=0,
            colors=palette,
            in_area_move=(0x00, 0x00, 0x00),
            area_move=(0x00, 0x00, 0x00, 0x00),
        )
        return bytes([1]) + layer

    if style == DynamicStyle.BREATHE:
        # Full-strip slow RGB crossfade + gentle brightness breathing (zero stepping)
        b_spd = _speed_pct_to_byte(speed, lo=200, hi=250)
        c_spd = _speed_pct_to_byte(speed, lo=205, hi=252)
        layer = encode_rgbic_layer(
            area_byte=0x00,
            ic_mode=0,
            ic_param=(0, 1),
            brightness_type=0x02,
            brightness_effects=((255, 55, 0, b_spd, 35, 15),),
            color_ic_byte=0x00,
            color_speed=c_spd,
            color_duration=25,
            colors=palette,
            in_area_move=(0x00, 0x00, 0x00),
            area_move=(0x00, 0x00, 0x00, 0x00),
        )
        return bytes([1]) + layer

    # Default: AURORA (2-layer smooth base crossfade + smooth drifting sub-pixel gradient)
    base_colors = palette[: max(2, min(3, len(palette)))]
    accent_colors = palette[1:] + palette[:1] if len(palette) > 2 else palette
    base_spd = _speed_pct_to_byte(speed, lo=205, hi=250)
    accent_spd = _speed_pct_to_byte(speed, lo=212, hi=253)

    layer0 = encode_rgbic_layer(
        area_byte=0x00,
        ic_mode=0,
        ic_param=(0, 1),
        brightness_type=0x02,
        brightness_effects=((255, 75, 1, 0, 0, 0),),
        color_ic_byte=0x00,
        color_speed=base_spd,
        color_duration=40,
        colors=base_colors,
        in_area_move=(0x03, 0x00, 0x80),
        area_move=(0x00, 0x00, 0x00, 0x00),
    )
    layer1 = encode_rgbic_layer(
        area_byte=0x00,
        ic_mode=1,
        ic_param=(0, 50),
        brightness_type=0x02,
        brightness_effects=((255, 35, 0, accent_spd, 20, 10),),
        color_ic_byte=0x01,
        color_speed=accent_spd,
        color_duration=1,
        colors=accent_colors,
        in_area_move=(0x00, 0x00, 0x00),
        area_move=(0x00, 0x00, 0xFF, 0x00),
    )
    return bytes([2]) + layer0 + layer1


def cmd_custom_dynamic_scene(
    colors: Sequence[tuple[int, int, int]],
    *,
    style: DynamicStyle = DynamicStyle.AURORA,
    speed: int = 50,
    scene_id: int = CUSTOM_DYNAMIC_SCENE_ID,
) -> list[bytes]:
    """Build full 0xA3 multi-packet upload + 0x33 0x05 0x04 activation frames."""
    payload = build_dynamic_scene_payload(colors, style=style, speed=speed)
    return cmd_scene_frames(
        scene_id,
        effect_bytes=payload,
        upload=True,
        multi_cmd_type=MULTI_CMD_SCENE_RGBIC,
    )
