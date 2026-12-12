# Govee H6097 Standalone BLE CLI Reference

[h6097_cli.py](../tools/h6097_cli.py) lets you discover, query, and control your **Govee TV Backlight 3 Lite (H6097)** directly over Bluetooth LE from macOS or Linux without Home Assistant.

---

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install bleak pycryptodome
```

> **Single BLE connection slot:** The H6097 only accepts **one** active BLE connection at a time. Before running CLI commands, close the Govee phone app and (if installed) temporarily toggle **Persistent connection** off in Home Assistant.

---

## General Usage

Both argument orders are accepted:

```bash
python3 tools/h6097_cli.py <command> <BLE_ADDRESS> [options]
python3 tools/h6097_cli.py <BLE_ADDRESS> <command> [options]
```

- `<BLE_ADDRESS>` is a MAC address on Linux (`AA:BB:CC:DD:EE:FF`) or a CoreBluetooth UUID on macOS (`A52654F3-5FDA-4448-1E8F-24445EDB3831`).
- Every device command accepts `--listen <seconds>` (default `2.0`) to control how long the CLI waits for BLE notifications after sending frames.
- Run `python3 tools/h6097_cli.py --help` or `python3 tools/h6097_cli.py <command> --help` for inline help.

---

## Offline Commands (No BLE Connection Needed)

### `scan` — Discover nearby Govee BLE devices
```bash
python3 tools/h6097_cli.py scan [--timeout 6.0]
```

### `scenes` — Browse / search all 240 official H6097 scenes
```bash
python3 tools/h6097_cli.py scenes
python3 tools/h6097_cli.py scenes --filter games
python3 tools/h6097_cli.py scenes --filter aurora
```
Lists each scene's numeric ID, category, exact name, and protocol type (`ROM`, `0xA3/01`, or `0xA3/02`).

---

## Device Commands

### `query` — Read all device states
Queries power, global brightness, active operating mode, gradual transition, power-off memory, video brightness/white balance/black-border/blank-screen, and 4-side relative brightness.
```bash
python3 tools/h6097_cli.py query <ADDR>
```

### `power` — Turn light on or off
```bash
python3 tools/h6097_cli.py power <ADDR> on
python3 tools/h6097_cli.py power <ADDR> off
```

### `brightness` — Set global brightness (`1–100`)
```bash
python3 tools/h6097_cli.py brightness <ADDR> 80
```

---

## Color & 14-Segment Commands

> **Segment indexing & physical layout:** `--segments` uses **0-based** indices `0..13` (comma-separated and/or ranges, e.g. `0-6`, `0,3,13`). Facing the TV, segments wrap **clockwise** starting from the **bottom-left** corner:
>
> `0` (bottom-left) → up left edge → left-to-right across top → down right edge → right-to-left along bottom → `13`.

### `rgb` — Set whole-strip or per-segment RGB color (`0–255` each)
```bash
# Whole strip (auto-splits into 0-6 + 7-13 to avoid H6097's 0xFF 0x3F firmware quirk)
python3 tools/h6097_cli.py rgb <ADDR> 255 20 147

# Selected segments
python3 tools/h6097_cli.py rgb <ADDR> 255 0 0 --segments 0-6
python3 tools/h6097_cli.py rgb <ADDR> 0 0 255 --segments 7-13
```

### `kelvin` — Set whole-strip or per-segment color temperature (`2000–9000` K)
```bash
python3 tools/h6097_cli.py kelvin <ADDR> 2700
python3 tools/h6097_cli.py kelvin <ADDR> 6500 --segments 0-6
```

### `seg-brightness` — Set per-segment relative brightness (`0–100`, `0` = off)
```bash
python3 tools/h6097_cli.py seg-brightness <ADDR> 30 --segments 0-6
python3 tools/h6097_cli.py seg-brightness <ADDR> 0 --segments 10-13
```

### `identify` — Light up segments `1..14` one by one
Useful for verifying physical strip orientation around your TV. Restores all segments to 100% brightness when finished.
```bash
python3 tools/h6097_cli.py identify <ADDR> [--delay 1.5]
```

---

## Scene, Video & Music Modes

### `scene` — Activate any of the 240 official H6097 scenes
Automatically uploads `0xA3` multi-packet bytecode for dynamic scenes before sending `0x33 0x05 0x04 <id>`. Quote names containing spaces.
```bash
python3 tools/h6097_cli.py scene <ADDR> Meteor
python3 tools/h6097_cli.py scene <ADDR> "Racing Game-A"
python3 tools/h6097_cli.py scene <ADDR> "Aurora-B"
python3 tools/h6097_cli.py scene <ADDR> Sunrise

# Or by numeric scene ID:
python3 tools/h6097_cli.py scene <ADDR> 2164

# Send 33 05 04 <id> only (skip 0xA3 upload):
python3 tools/h6097_cli.py scene <ADDR> 0 --no-upload
```

### `palette` — Upload a custom animated dynamic scene (or 14-segment gradient)
Creates a custom `ParamsV2` RGBIC dynamic scene from hex colors or a local album-art image file (uses Pillow).
```bash
# Custom hex colors with Aurora / Flow / Wave / Breathe / Static style
python3 tools/h6097_cli.py palette <ADDR> --colors "#ff1493,#7800ff,#00c8ff" --style aurora --speed 50
python3 tools/h6097_cli.py palette <ADDR> --colors "#ff5000,#ffcc00,#ff0066" --style flow --speed 60

# Extract palette from a local album cover image (pip install pillow)
python3 tools/h6097_cli.py palette <ADDR> --image cover.jpg --style aurora --speed 50

# Boost sRGB pastels for richer saturation on linear RGB LEDs (gamma 2.2)
python3 tools/h6097_cli.py palette <ADDR> --image cover.jpg --style aurora --speed 50 --boost
```

### `video` — Activate camera Video Mode & optional parameters
```bash
# Movie mode (smoother transitions), Part (per-zone matching)
python3 tools/h6097_cli.py video <ADDR> --content movie --area part --saturation 50

# Game mode (faster response), Part
python3 tools/h6097_cli.py video <ADDR> --content game --area part --saturation 70

# Full option example
python3 tools/h6097_cli.py video <ADDR> \
  --content movie \
  --area part \
  --saturation 50 \
  --sound \
  --sound-sens 60 \
  --rel-brightness 100 \
  --white-balance 50 \
  --black-border on \
  --blank-screen off \
  --sides 50,50,50,50
```

| Flag | Values | Default | Description |
|---|---|---|---|
| `--content` | `movie`, `game` | `movie` | `game` reacts faster with less smoothing; `movie` fades gently |
| `--area` | `part`, `all` | `part` | `part` matches zones independently; `all` averages the whole screen |
| `--saturation` | `1–100` | `50` | Video color saturation |
| `--sound` | flag | off | Enable video sound effects |
| `--sound-sens` | `0–100` | `50` | Sound-effects sensitivity |
| `--rel-brightness` | `1–100` | — | Whole-strip video relative brightness |
| `--white-balance` | `0–100` | — | White balance calibration slider |
| `--black-border` | `on`, `off` | — | Letterbox black border removal |
| `--blank-screen` | `on`, `off` | — | Auto-off blank screen detection |
| `--sides` | `L,T,R,B` (`1–100`) | — | Per-side relative brightness (Left, Top, Right, Bottom) |

### `music` — Activate onboard-mic Music Mode
Uses the microphone built into the H6097 control box (runs standalone on the device).
```bash
python3 tools/h6097_cli.py music <ADDR> --effect energic --sensitivity 75
python3 tools/h6097_cli.py music <ADDR> --effect rhythm --sensitivity 80 --static --rgb 255,0,128
```

| Flag | Values | Default | Description |
|---|---|---|---|
| `--effect` | `rhythm`, `energic`, `rolling`, `spectrum`, `beat`, `torch`, `rainbow_circle` | `energic` | Music visualization style |
| `--sensitivity` | `0–99` | `75` | Onboard mic sensitivity |
| `--static` | flag | off | Static rhythm mode (only applies to `rhythm`) |
| `--rgb` | `R,G,B` | auto | Custom color (disables auto color) |

---

## Device Settings

### `gradual` — Toggle smooth color transitions
```bash
python3 tools/h6097_cli.py gradual <ADDR> on
python3 tools/h6097_cli.py gradual <ADDR> off
```

### `memory` — Set power-off recovery behavior
```bash
python3 tools/h6097_cli.py memory <ADDR> restore
python3 tools/h6097_cli.py memory <ADDR> turn_on
python3 tools/h6097_cli.py memory <ADDR> stay_off
```
