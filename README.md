# Govee TV Backlight 3 Lite (H6097) – Home Assistant Integration (HACS)

Full local-push Bluetooth LE control for the **Govee TV Backlight 3 Lite (H6097)** with zero cloud dependency. Protocol reverse-engineered directly from Govee Home APK v7.3.15 (`goodsType = 273`, 14 controllable segments).

---

## Features & Entities

| Platform | Entity | Capabilities |
|---|---|---|
| `light` | `light.<name>` | Power, global brightness (`1–100%`), whole-strip RGB, Kelvin color temperature (`2000K–9000K`), and all **240 official H6097 scenes** (12 built-in ROM + 228 dynamic `0xA3` scenes across 12 categories) via `effect_list` |
| `light` | `light.<name>_segment_1` … `_segment_14` | Individual RGB, Kelvin color temperature, and relative brightness (`0–100%`, `0` = off) for each of the H6097's 14 segments (clockwise from bottom-left; toggleable in Options) |
| `select` | `select.<name>_operating_mode` | Switch between `Color`, `Video`, `Scene`, and `Music` |
| `select` | `select.<name>_video_area` | Video sampling area (`Part` vs. `All`) |
| `select` | `select.<name>_video_content` | Video preset (`Movie` vs. `Game`) |
| `select` | `select.<name>_music_effect` | `Rhythm`, `Energic`, `Rolling`, `Spectrum`, `Beat`, `Torch`, `Rainbow Circle` |
| `select` | `select.<name>_power_off_memory` | Power-off recovery: `Restore previous`, `Turn on`, `Stay off` (`0x41`) |
| `number` | `number.<name>_video_saturation` | Video saturation (`1–100%`) |
| `number` | `number.<name>_video_relative_brightness` | Video whole relative brightness (`1–100%`) |
| `number` | `number.<name>_video_white_balance` | Video white balance slider (`0–100`) |
| `number` | `number.<name>_video_sound_sensitivity` | Video sound-effects sensitivity (`0–100%`) |
| `number` | `number.<name>_video_brightness_left/top/right/bottom` | Per-side relative brightness (`1–100%`) |
| `number` | `number.<name>_music_sensitivity` | Music mic sensitivity (`0–99%`) |
| `switch` | `switch.<name>_persistent_connection` | Toggle Persistent vs. On-Demand BLE mode at runtime |
| `switch` | `switch.<name>_media_art_sync` | Auto-sync album-art colors from your configured `media_player` into animated `0xA3` dynamic scenes on every track change |
| `switch` | `switch.<name>_media_art_color_boost` | Apply LED gamma (2.2) saturation boost to extracted album-art colors (off by default; re-syncs live when toggled) |
| `switch` | `switch.<name>_media_art_smooth_transition` | Soft brightness dip-and-bloom transition when switching between tracks (on by default) |
| `switch` | `switch.<name>_smooth_color_transition` | Gradual/smooth color transition (`0xA3`) |
| `switch` | `switch.<name>_video_sound_effects` | Video sound effects toggle |
| `switch` | `switch.<name>_black_border_removal` | Letterbox black border removal |
| `switch` | `switch.<name>_blank_screen_detection` | Blank screen auto-off detection |
| `switch` | `switch.<name>_music_auto_color` | Music auto color vs. custom color |
| `switch` | `switch.<name>_music_dynamic_rhythm` | Dynamic vs. static Rhythm mode |

### Batch Segment Service (`govee_h6097.set_segments`)

Update multiple segments (1-based: `1–14`) in one automation call:

```yaml
action: govee_h6097.set_segments
data:
  segments: [1, 2, 3, 4, 5]
  rgb_color: [255, 40, 0]
  brightness_pct: 80
```

### Dynamic Album-Art / Custom Palette Sync (`govee_h6097.sync_media_art`)

Select your `media_player` (e.g. `media_player.living_room_display`) and preferred animation style (`Aurora`, `Flow`, `Wave`, `Breathe`, or `Static`) in **Settings → Devices & Services → Govee H6097 → Configure**, then toggle **`Media art sync`** ON for automatic track-change syncing — or trigger it on demand:

```yaml
action: govee_h6097.sync_media_art
data:
  media_player: media_player.living_room_display
  style: aurora
  speed: 50
  color_boost: false
  transition: true
```

---

## Installation

### Via HACS
1. Open **HACS → Integrations → ⋮ → Custom repositories**.
2. Add your repository URL as category **Integration**.
3. Install **Govee TV Backlight 3 Lite (H6097)** and restart Home Assistant.
4. Go to **Settings → Devices & Services → Add Integration → Govee TV Backlight 3 Lite (H6097)** (or accept Bluetooth auto-discovery).

### Manual
Copy `custom_components/govee_h6097/` into `<ha_config>/custom_components/govee_h6097/` and restart Home Assistant.

---

## Standalone BLE CLI Tester

You can test every H6097 BLE command directly from macOS/Linux without Home Assistant:

```bash
pip install bleak pycryptodome
python3 tools/h6097_cli.py scan
python3 tools/h6097_cli.py scenes --filter games
python3 tools/h6097_cli.py query <BLE_ADDRESS>
python3 tools/h6097_cli.py rgb <BLE_ADDRESS> 255 0 128 --segments 0-6
python3 tools/h6097_cli.py kelvin <BLE_ADDRESS> 2700
python3 tools/h6097_cli.py scene <BLE_ADDRESS> "Racing Game-A"
python3 tools/h6097_cli.py video <BLE_ADDRESS> --area part --content movie --saturation 70
python3 tools/h6097_cli.py identify <BLE_ADDRESS>
```

---

## Protocol Documentation, CLI Reference & Tests

- Standalone CLI reference: `docs/CLI.md`
- Full byte-level protocol specification: `docs/PROTOCOL_H6097.md`
- Pure-Python unit tests (zero HA required):
  ```bash
  pytest tests/
  ```

## License

[MIT](LICENSE)
