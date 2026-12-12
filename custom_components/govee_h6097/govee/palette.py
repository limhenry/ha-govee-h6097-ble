"""Vibrant color-palette extraction from album art / cover images (Pillow).

Uses median-cut quantization (same core algorithm as Color Thief) followed by
vibrancy filtering, perceptual deduplication, and gentle saturation boost so
extracted colors look rich on an RGBIC TV backlight.
"""

from __future__ import annotations

import colorsys
from io import BytesIO
import math
from typing import Sequence


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return math.sqrt(
        (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2
    )


def boost_color_for_led(
    rgb: tuple[int, int, int],
    *,
    gamma: float = 2.2,
    min_value: float = 0.55,
    sat_boost: float = 1.15,
) -> tuple[int, int, int]:
    """Apply LED gamma correction and normalize peak brightness for vivid wall glow.

    Monitor sRGB pastels (e.g. #eb6a7c) have high secondary channels that mix
    white light on linear-PWM RGB LEDs. Applying gamma (~2.2) before normalizing
    peak value keeps hues rich and saturated behind a TV.
    """
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    _h, s, v = colorsys.rgb_to_hsv(r, g, b)

    # Preserve genuine whites / greys without artificially tinting them
    if s < 0.12:
        val = round(max(min_value, v) * 255)
        return (val, val, val)

    rl, gl, bl = r**gamma, g**gamma, b**gamma
    peak = max(rl, gl, bl)
    if peak > 0:
        scale = max(min_value, min(1.0, v * 1.1)) / peak
        rl, gl, bl = min(1.0, rl * scale), min(1.0, gl * scale), min(1.0, bl * scale)

    h2, s2, v2 = colorsys.rgb_to_hsv(rl, gl, bl)
    s2 = min(1.0, s2 * sat_boost)
    v2 = max(min_value, min(1.0, v2))
    rr, gg, bb = colorsys.hsv_to_rgb(h2, s2, v2)
    return (round(rr * 255), round(gg * 255), round(bb * 255))


def extract_palette_from_image(
    image_bytes: bytes,
    num_colors: int = 5,
    *,
    color_boost: bool = False,
) -> list[tuple[int, int, int]]:
    """Extract `num_colors` vibrant RGB tuples from raw JPEG/PNG/WebP bytes.

    Requires Pillow (`PIL`), which is bundled with Home Assistant Core.
    """
    from PIL import Image  # Lazy import so zero-dep protocol tests still run

    target_count = max(1, min(8, int(num_colors)))
    with Image.open(BytesIO(image_bytes)) as img:
        rgb_img = img.convert("RGB")
        rgb_img.thumbnail((120, 120))
        quantized = rgb_img.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
        raw_palette = quantized.getpalette() or []
        counts = quantized.getcolors(maxcolors=32) or []

    total_pixels = sum(c for c, _ in counts) or 1
    candidates: list[tuple[float, tuple[int, int, int]]] = []
    fallback_candidates: list[tuple[float, tuple[int, int, int]]] = []

    for count, idx in counts:
        base = idx * 3
        if base + 2 >= len(raw_palette):
            continue
        rgb = (raw_palette[base], raw_palette[base + 1], raw_palette[base + 2])
        h, s, v = colorsys.rgb_to_hsv(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
        coverage = count / total_pixels
        fallback_candidates.append((coverage * (0.3 + v), rgb))

        # Skip near-black shadows / borders and washed-out greys
        if v < 0.16 or (s < 0.14 and v > 0.88):
            continue
        # Balance vibrancy and coverage so accent colors aren't drowned out
        score = (0.35 + s * 1.4) * (0.25 + v) * (coverage**0.45)
        candidates.append((score, rgb))

    ranked = sorted(candidates, key=lambda item: item[0], reverse=True)
    if not ranked:
        ranked = sorted(fallback_candidates, key=lambda item: item[0], reverse=True)

    selected: list[tuple[int, int, int]] = []
    # Pass 1: pick visually distinct colors (distance >= 55)
    for _, rgb in ranked:
        candidate = boost_color_for_led(rgb) if color_boost else rgb
        if all(_rgb_distance(candidate, existing) >= 55.0 for existing in selected):
            selected.append(candidate)
            if len(selected) >= target_count:
                break

    # Pass 2: relax distance threshold if cover is monochromatic / two-tone
    if len(selected) < min(2, target_count):
        for _, rgb in ranked:
            candidate = boost_color_for_led(rgb) if color_boost else rgb
            if all(_rgb_distance(candidate, existing) >= 22.0 for existing in selected):
                selected.append(candidate)
                if len(selected) >= target_count:
                    break

    if not selected:
        selected = [(255, 255, 255)]

    return selected


def interpolate_palette(
    colors: Sequence[tuple[int, int, int]],
    count: int = 14,
) -> list[tuple[int, int, int]]:
    """Smoothly spread a color palette around `count` segments in a closed loop."""
    if not colors:
        return [(255, 255, 255)] * count
    if len(colors) == 1:
        return [colors[0]] * count

    n = len(colors)
    out: list[tuple[int, int, int]] = []
    for i in range(count):
        pos = (i / count) * n
        idx0 = int(pos) % n
        idx1 = (idx0 + 1) % n
        frac = pos - int(pos)
        c0 = colors[idx0]
        c1 = colors[idx1]
        out.append(
            (
                round(c0[0] + (c1[0] - c0[0]) * frac),
                round(c0[1] + (c1[1] - c0[1]) * frac),
                round(c0[2] + (c1[2] - c0[2]) * frac),
            )
        )
    return out
