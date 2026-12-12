#!/usr/bin/env python3
"""Standalone BLE CLI for live-testing Govee H6097 commands from macOS/Linux.

Requirements:
    pip install bleak pycryptodome

Examples:
    python3 tools/h6097_cli.py scan
    python3 tools/h6097_cli.py query <ADDRESS>
    python3 tools/h6097_cli.py power <ADDRESS> on
    python3 tools/h6097_cli.py brightness <ADDRESS> 75
    python3 tools/h6097_cli.py rgb <ADDRESS> 255 0 128
    python3 tools/h6097_cli.py rgb <ADDRESS> 0 255 0 --segments 0,1,2,3
    python3 tools/h6097_cli.py seg-brightness <ADDRESS> 50 --segments 0,1
    python3 tools/h6097_cli.py kelvin <ADDRESS> 3500
    python3 tools/h6097_cli.py scene <ADDRESS> Aurora
    python3 tools/h6097_cli.py video <ADDRESS> --area part --content movie --vividness 60
    python3 tools/h6097_cli.py music <ADDRESS> --effect energic --sensitivity 80
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Allow running directly from repo root without installing as a package
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "custom_components" / "govee_h6097"))

from bleak import BleakClient, BleakScanner  # type: ignore[import-untyped]

from govee.crypto import (
    NOTIFY_UUID,
    WRITE_UUID,
    encrypt_command,
    make_hs1_frame,
    make_hs2_frame,
    parse_hs1_response,
)
from govee.dynamic_scene import (
    CUSTOM_DYNAMIC_SCENE_ID,
    DynamicStyle,
    cmd_custom_dynamic_scene,
)
from govee.palette import (
    boost_color_for_led,
    extract_palette_from_image,
    interpolate_palette,
)
from govee.protocol import (
    SCENE_CATALOG,
    cmd_black_border_remove,
    cmd_black_screen,
    cmd_brightness,
    cmd_color_rgb,
    cmd_color_rgb_frames,
    cmd_color_temp,
    cmd_color_temp_frames,
    cmd_gradual,
    cmd_music_mode,
    cmd_power,
    cmd_power_memory,
    cmd_query_black_border_remove,
    cmd_query_black_screen,
    cmd_query_brightness,
    cmd_query_gradual,
    cmd_query_mode,
    cmd_query_power,
    cmd_query_power_memory,
    cmd_query_side_relative_brightness,
    cmd_query_video_whole_brightness,
    cmd_query_white_balance,
    cmd_scene,
    cmd_scene_frames,
    cmd_segment_brightness,
    cmd_side_relative_brightness,
    cmd_video_mode,
    cmd_video_whole_brightness,
    cmd_white_balance,
    parse_notification,
)
from govee.scanner import is_govee_device
from govee.scenes import SCENES
from govee.state import MusicEffect, PowerOnMemory, VideoArea, VideoContent


def _parse_segments(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            out.extend(range(int(lo), int(hi) + 1))
        elif part:
            out.append(int(part))
    return out


async def do_scan(timeout: float) -> None:
    print(f"Scanning for Govee BLE devices ({timeout:.0f}s)...")
    devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
    found = 0
    for dev, adv in devices.values():
        if is_govee_device(adv.local_name or dev.name, adv.service_uuids):
            found += 1
            print(
                f"  {dev.address}  name={adv.local_name or dev.name!r}  "
                f"rssi={adv.rssi}  uuids={adv.service_uuids}"
            )
    if not found:
        print("  No Govee devices found.")


async def send_frames(address: str, frames: list[bytes], listen_seconds: float) -> None:
    async with BleakClient(address) as client:
        print(f"Connected to {address}")
        hs_queue: asyncio.Queue[bytes] = asyncio.Queue()

        def on_hs(_char: object, data: bytearray) -> None:
            hs_queue.put_nowait(bytes(data))

        await client.start_notify(NOTIFY_UUID, on_hs)
        await asyncio.sleep(0.05)

        await client.write_gatt_char(WRITE_UUID, make_hs1_frame(), response=False)
        resp1 = await asyncio.wait_for(hs_queue.get(), timeout=6.0)
        session_key = parse_hs1_response(resp1)
        if session_key is None:
            raise RuntimeError("HS1 handshake failed")
        print(f"Handshake OK (session key: {session_key.hex()})")

        await client.write_gatt_char(WRITE_UUID, make_hs2_frame(), response=False)
        try:
            await asyncio.wait_for(hs_queue.get(), timeout=1.0)
        except asyncio.TimeoutError:
            pass
        await client.stop_notify(NOTIFY_UUID)

        def on_notify(_char: object, data: bytearray) -> None:
            parsed = parse_notification(bytes(data), session_key)
            plain_hex = parsed.plain.hex(" ") if parsed.plain else "(undecrypted)"
            print(f"  <- [{parsed.type.value}] {plain_hex}")
            if parsed.state_update:
                non_null = {
                    k: v
                    for k, v in vars(parsed.state_update).items()
                    if v is not None
                }
                if non_null:
                    print(f"     parsed: {non_null}")

        await client.start_notify(NOTIFY_UUID, on_notify)

        for frame in frames:
            print(f"  -> {frame.hex(' ')}")
            await client.write_gatt_char(
                WRITE_UUID, encrypt_command(session_key, frame), response=False
            )
            await asyncio.sleep(0.15)

        if listen_seconds > 0:
            await asyncio.sleep(listen_seconds)

        await client.stop_notify(NOTIFY_UUID)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Govee H6097 BLE CLI tester")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_scan = sub.add_parser("scan", help="Scan for nearby Govee BLE devices")
    sp_scan.add_argument("--timeout", type=float, default=6.0)

    sp_scenes = sub.add_parser("scenes", help="List available H6097 scenes (offline)")
    sp_scenes.add_argument("--filter", help="Substring filter on scene name or category")

    def add_device_cmd(name: str, help_text: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("address", help="BLE MAC address or macOS CoreBluetooth UUID")
        sp.add_argument("--listen", type=float, default=2.0)
        return sp

    add_device_cmd("query", "Query all readable H6097 states")

    sp = add_device_cmd("power", "Turn light on/off")
    sp.add_argument("state", choices=["on", "off"])

    sp = add_device_cmd("brightness", "Set global brightness (1..100)")
    sp.add_argument("level", type=int)

    sp = add_device_cmd("rgb", "Set whole-strip or segment RGB")
    sp.add_argument("r", type=int)
    sp.add_argument("g", type=int)
    sp.add_argument("b", type=int)
    sp.add_argument("--segments", help="Comma/range list of 0-based segments, e.g. 0-3,13")

    sp = add_device_cmd("kelvin", "Set whole-strip or segment color temp (2000..9000)")
    sp.add_argument("kelvin", type=int)
    sp.add_argument("--segments", help="Optional 0-based segment list")

    sp = add_device_cmd("seg-brightness", "Set relative brightness (0..100) for segments")
    sp.add_argument("level", type=int)
    sp.add_argument("--segments", required=True, help="0-based segment list, e.g. 0,1,2")

    sp = add_device_cmd("scene", "Activate a built-in or dynamic RGBIC scene by name or ID")
    sp.add_argument("scene", help="Scene name (e.g. Aurora, Fire, Sunrise) or integer ID")
    sp.add_argument(
        "--no-upload",
        action="store_true",
        help="Skip 0xA3 dynamic bytecode upload (send 33 05 04 <id> only)",
    )

    sp = add_device_cmd("video", "Activate Video Mode & optional params")
    sp.add_argument("--area", choices=["part", "all"], default="part")
    sp.add_argument("--content", choices=["movie", "game"], default="movie")
    sp.add_argument("--saturation", type=int, default=50)
    sp.add_argument("--sound", action="store_true")
    sp.add_argument("--sound-sens", type=int, default=50)
    sp.add_argument("--rel-brightness", type=int)
    sp.add_argument("--white-balance", type=int)
    sp.add_argument("--black-border", choices=["on", "off"])
    sp.add_argument("--blank-screen", choices=["on", "off"])
    sp.add_argument("--sides", help="left,top,right,bottom (1..100 each)")

    sp = add_device_cmd("music", "Activate Music Mode")
    sp.add_argument(
        "--effect",
        choices=[e.value for e in MusicEffect],
        default=MusicEffect.ENERGIC.value,
    )
    sp.add_argument("--sensitivity", type=int, default=75)
    sp.add_argument("--static", action="store_true")
    sp.add_argument("--rgb", help="Custom R,G,B (disables auto color)")

    sp = add_device_cmd("gradual", "Toggle smooth/gradual transition")
    sp.add_argument("state", choices=["on", "off"])

    sp = add_device_cmd("memory", "Set power-off recovery mode")
    sp.add_argument("mode", choices=[m.value for m in PowerOnMemory])

    sp = add_device_cmd(
        "identify",
        "Light up segments 1..14 one by one in bright colors to map physical positions",
    )
    sp.add_argument("--delay", type=float, default=1.5, help="Seconds per segment")

    sp = add_device_cmd(
        "palette",
        "Upload a custom animated scene or 14-segment gradient from colors or an image",
    )
    sp.add_argument(
        "--colors",
        help="Comma-separated hex colors, e.g. '#ff1493,#7800ff,#00c8ff'",
    )
    sp.add_argument(
        "--image",
        help="Path to a local album-art image file (requires pillow)",
    )
    sp.add_argument(
        "--style",
        choices=[s.value for s in DynamicStyle],
        default=DynamicStyle.AURORA.value,
    )
    sp.add_argument("--speed", type=int, default=50)
    sp.add_argument("--num-colors", type=int, default=5)
    sp.add_argument(
        "--boost",
        action="store_true",
        help="Apply LED gamma (2.2) color saturation boost",
    )
    sp.add_argument("--scene-id", type=int, default=CUSTOM_DYNAMIC_SCENE_ID)

    return p


_SUBCOMMANDS = {
    "scan",
    "scenes",
    "query",
    "power",
    "brightness",
    "rgb",
    "kelvin",
    "seg-brightness",
    "scene",
    "video",
    "music",
    "gradual",
    "memory",
    "identify",
    "palette",
}


_IDENTIFY_PALETTE: list[tuple[str, tuple[int, int, int]]] = [
    ("RED", (255, 0, 0)),
    ("GREEN", (0, 255, 0)),
    ("BLUE", (0, 0, 255)),
    ("YELLOW", (255, 255, 0)),
    ("CYAN", (0, 255, 255)),
    ("MAGENTA", (255, 0, 255)),
    ("WHITE", (255, 255, 255)),
]


async def do_identify(address: str, delay: float) -> None:
    """Connect once and light up each segment (1..14) individually in sequence."""
    async with BleakClient(address) as client:
        print(f"Connected to {address}")
        hs_queue: asyncio.Queue[bytes] = asyncio.Queue()

        def on_hs(_char: object, data: bytearray) -> None:
            hs_queue.put_nowait(bytes(data))

        await client.start_notify(NOTIFY_UUID, on_hs)
        await asyncio.sleep(0.05)
        await client.write_gatt_char(WRITE_UUID, make_hs1_frame(), response=False)
        resp1 = await asyncio.wait_for(hs_queue.get(), timeout=6.0)
        session_key = parse_hs1_response(resp1)
        if session_key is None:
            raise RuntimeError("HS1 handshake failed")
        await client.write_gatt_char(WRITE_UUID, make_hs2_frame(), response=False)
        try:
            await asyncio.wait_for(hs_queue.get(), timeout=1.0)
        except asyncio.TimeoutError:
            pass
        await client.stop_notify(NOTIFY_UUID)

        async def send(frame: bytes) -> None:
            await client.write_gatt_char(
                WRITE_UUID, encrypt_command(session_key, frame), response=False
            )
            await asyncio.sleep(0.08)

        await send(cmd_power(True))
        await send(cmd_segment_brightness(0, range(14)))
        for idx in range(14):
            color_name, (r, g, b) = _IDENTIFY_PALETTE[idx % len(_IDENTIFY_PALETTE)]
            print(f"  Segment {idx + 1:2d} (index {idx:2d}) -> {color_name}")
            if idx > 0:
                await send(cmd_segment_brightness(0, [idx - 1]))
            await send(cmd_color_rgb(r, g, b, [idx]))
            await send(cmd_segment_brightness(100, [idx]))
            await asyncio.sleep(delay)

        # Leave all 14 segments back at 100% brightness
        await send(cmd_segment_brightness(100, range(14)))
        print("Done! All segments restored to 100% brightness.")


def main() -> None:
    argv = list(sys.argv[1:])
    # Allow both `<cmd> <address> ...` and `<address> <cmd> ...`
    if len(argv) >= 2 and argv[0] not in _SUBCOMMANDS and argv[1] in _SUBCOMMANDS:
        argv[0], argv[1] = argv[1], argv[0]
    args = build_parser().parse_args(argv)
    if args.cmd == "scan":
        asyncio.run(do_scan(args.timeout))
        return
    if args.cmd == "scenes":
        q = (args.filter or "").lower()
        shown = 0
        for s in SCENES:
            if q and q not in s.name.lower() and q not in s.category.lower():
                continue
            kind = "ROM" if not s.effect_b64 else f"0xA3/{s.multi_cmd_type:02x}"
            print(f"{s.scene_id:5d}  [{s.category:19s}]  {s.name}  ({kind})")
            shown += 1
        print(f"\nTotal: {shown} scene(s)")
        return
    if args.cmd == "identify":
        asyncio.run(do_identify(args.address, args.delay))
        return

    frames: list[bytes] = []
    if args.cmd == "query":
        frames = [
            cmd_query_power(),
            cmd_query_brightness(),
            cmd_query_mode(),
            cmd_query_gradual(),
            cmd_query_power_memory(),
            cmd_query_video_whole_brightness(),
            cmd_query_white_balance(),
            cmd_query_black_border_remove(),
            cmd_query_black_screen(),
            cmd_query_side_relative_brightness(),
        ]
    elif args.cmd == "power":
        frames = [cmd_power(args.state == "on")]
    elif args.cmd == "brightness":
        frames = [cmd_brightness(args.level)]
    elif args.cmd == "rgb":
        frames = cmd_color_rgb_frames(args.r, args.g, args.b, _parse_segments(args.segments))
    elif args.cmd == "kelvin":
        frames = cmd_color_temp_frames(args.kelvin, _parse_segments(args.segments))
    elif args.cmd == "seg-brightness":
        frames = [cmd_segment_brightness(args.level, _parse_segments(args.segments))]
    elif args.cmd == "scene":
        if args.scene.isdigit():
            sid = int(args.scene)
        else:
            matches = {k.lower(): v for k, v in SCENE_CATALOG.items()}
            if args.scene.lower() not in matches:
                print(f"Unknown scene {args.scene!r}. Available: {', '.join(sorted(SCENE_CATALOG))}")
                sys.exit(2)
            sid = matches[args.scene.lower()]
        frames = cmd_scene_frames(sid, upload=not args.no_upload)
    elif args.cmd == "video":
        frames = [
            cmd_video_mode(
                area=VideoArea(args.area),
                content=VideoContent(args.content),
                saturation=args.saturation,
                sound_effects=args.sound,
                sound_sensitivity=args.sound_sens,
            )
        ]
        if args.rel_brightness is not None:
            frames.append(cmd_video_whole_brightness(args.rel_brightness))
        if args.white_balance is not None:
            frames.append(cmd_white_balance(args.white_balance))
        if args.black_border is not None:
            frames.append(cmd_black_border_remove(args.black_border == "on"))
        if args.blank_screen is not None:
            frames.append(cmd_black_screen(args.blank_screen == "on"))
        if args.sides:
            l_val, t_val, r_val, b_val = [int(x) for x in args.sides.split(",")]
            frames.append(cmd_side_relative_brightness(l_val, t_val, r_val, b_val))
    elif args.cmd == "music":
        auto_color = args.rgb is None
        rgb = tuple(int(x) for x in args.rgb.split(",")) if args.rgb else (255, 0, 0)
        frames = [
            cmd_music_mode(
                effect=MusicEffect(args.effect),
                sensitivity=args.sensitivity,
                dynamic=not args.static,
                auto_color=auto_color,
                rgb=rgb,  # type: ignore[arg-type]
            )
        ]
    elif args.cmd == "gradual":
        frames = [cmd_gradual(args.state == "on")]
    elif args.cmd == "memory":
        frames = [cmd_power_memory(PowerOnMemory(args.mode))]
    elif args.cmd == "palette":
        rgb_list: list[tuple[int, int, int]] = []
        if args.colors:
            for token in args.colors.split(","):
                hx = token.strip().lstrip("#")
                if len(hx) != 6:
                    print(f"Invalid hex color: {token!r} (expected #RRGGBB)")
                    sys.exit(2)
                rgb_list.append((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)))
        elif args.image:
            raw_img = Path(args.image).read_bytes()
            rgb_list = extract_palette_from_image(raw_img, num_colors=args.num_colors)
            print("Extracted palette:", [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in rgb_list])
        else:
            print("Provide either --colors '#ff1493,#00c8ff' or --image /path/to/cover.jpg")
            sys.exit(2)

        if args.boost:
            rgb_list = [boost_color_for_led(c) for c in rgb_list]
            print("Boosted palette:", [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in rgb_list])

        style = DynamicStyle(args.style)
        if style == DynamicStyle.STATIC:
            seg_colors = interpolate_palette(rgb_list, 14)
            grouped: dict[tuple[int, int, int], list[int]] = {}
            for idx, c in enumerate(seg_colors):
                grouped.setdefault(c, []).append(idx)
            for c, segs in grouped.items():
                frames.extend(cmd_color_rgb_frames(*c, segments=segs))
        else:
            frames = cmd_custom_dynamic_scene(
                rgb_list, style=style, speed=args.speed, scene_id=args.scene_id
            )

    asyncio.run(send_frames(args.address, frames, args.listen))


if __name__ == "__main__":
    main()
