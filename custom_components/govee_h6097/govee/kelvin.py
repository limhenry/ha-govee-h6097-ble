"""Official Govee Kelvin-to-RGB lookup table.

Extracted directly from com.govee.base2home.Constant.Y1 (APK v7.3.15).
Used by Color V2 (0x33 0x05 0x15 0x01) color-temperature frames.
"""

from __future__ import annotations

MIN_KELVIN = 2000
MAX_KELVIN = 9000

# Official Kelvin -> (R, G, B) table from Constant.Y1
KELVIN_TO_RGB: dict[int, tuple[int, int, int]] = {
    1000: (255, 51, 0),
    1100: (255, 69, 0),
    1200: (255, 82, 0),
    1300: (255, 93, 0),
    1400: (255, 102, 0),
    1500: (255, 111, 0),
    1600: (255, 118, 0),
    1700: (255, 124, 0),
    1800: (255, 130, 0),
    1900: (255, 135, 0),
    2000: (255, 141, 11),
    2100: (255, 146, 29),
    2200: (255, 152, 41),
    2300: (255, 157, 51),
    2400: (255, 162, 60),
    2500: (255, 166, 69),
    2600: (255, 170, 77),
    2700: (255, 174, 84),
    2800: (255, 178, 91),
    2900: (255, 182, 98),
    3000: (255, 185, 105),
    3100: (255, 189, 111),
    3200: (255, 192, 118),
    3300: (255, 195, 124),
    3400: (255, 198, 130),
    3500: (255, 201, 135),
    3600: (255, 203, 141),
    3700: (255, 206, 146),
    3800: (255, 208, 151),
    3900: (255, 211, 156),
    4000: (255, 213, 161),
    4100: (255, 215, 166),
    4200: (255, 217, 171),
    4300: (255, 219, 175),
    4400: (255, 221, 180),
    4500: (255, 223, 184),
    4600: (255, 225, 188),
    4700: (255, 226, 192),
    4800: (255, 228, 196),
    4900: (255, 229, 200),
    5000: (255, 231, 204),
    5100: (255, 232, 208),
    5200: (255, 234, 211),
    5300: (255, 235, 215),
    5400: (255, 237, 218),
    5500: (255, 238, 222),
    5600: (255, 239, 225),
    5700: (255, 240, 228),
    5800: (255, 241, 231),
    5900: (255, 243, 234),
    6000: (255, 244, 237),
    6100: (255, 245, 240),
    6200: (255, 246, 243),
    6300: (255, 247, 247),
    6400: (255, 248, 248),
    6500: (255, 249, 251),
    6600: (255, 249, 253),
    6700: (254, 250, 255),
    6800: (252, 248, 255),
    6900: (250, 247, 255),
    7000: (247, 245, 255),
    7200: (243, 243, 255),
    8000: (229, 233, 255),
    8200: (227, 232, 255),
    9000: (217, 225, 255),
    9400: (213, 222, 255),
    10000: (207, 218, 255),
}

_SORTED_KELVINS = sorted(KELVIN_TO_RGB.keys())


def clamp_kelvin(kelvin: int) -> int:
    """Clamp Kelvin to H6097's supported range (2000K–9000K)."""
    return max(MIN_KELVIN, min(MAX_KELVIN, int(kelvin)))


def kelvin_to_rgb(kelvin: int) -> tuple[int, int, int]:
    """Return the official Govee RGB approximation for a Kelvin color temperature.

    Matches Constant.getTemColorByKelvin() by selecting the nearest table entry
    (or linear interpolation when strictly between sparse entries above 7000K).
    """
    k = clamp_kelvin(kelvin)
    if k in KELVIN_TO_RGB:
        return KELVIN_TO_RGB[k]

    # Find surrounding table points for smooth interpolation
    lo = _SORTED_KELVINS[0]
    hi = _SORTED_KELVINS[-1]
    for candidate in _SORTED_KELVINS:
        if candidate <= k:
            lo = candidate
        if candidate >= k:
            hi = candidate
            break
    if lo == hi:
        return KELVIN_TO_RGB[lo]
    t = (k - lo) / (hi - lo)
    r0, g0, b0 = KELVIN_TO_RGB[lo]
    r1, g1, b1 = KELVIN_TO_RGB[hi]
    return (
        round(r0 + (r1 - r0) * t),
        round(g0 + (g1 - g0) * t),
        round(b0 + (b1 - b0) * t),
    )
