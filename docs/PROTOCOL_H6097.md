# Govee TV Backlight 3 Lite (H6097) — BLE Protocol Specification

Reverse-engineered from **Govee Home Android APK v7.3.15** (`com.govee.base2light.*`, `com.govee.base2home.*`, `com.govee.pact_tvlightv4.*`, `com.govee.encryp.ble.*`).

---

## 1. Device Identity & Geometry

| Property | Value | APK Source |
|---|---|---|
| SKU | `H6097` | `assets/categories.json` |
| Product Name | Govee TV Backlight 3 Lite | `assets/categories.json` |
| `goodsType` | `273` (`GoodsType.Gh`) | `com.govee.base2home.pact.GoodsType` |
| LED ICs (`ic`) | `24` | `assets/categories.json` |
| Controllable Segments (`colorPiece`) | **`14`** | `ColorPieceConfig.Config.N()` → `e()` → `14` |
| Component Config | `[15, 7, 9, 10, 8, 11, 12, 20, 23]` | `assets/localSkuComponentConfigs.json` |
| Brightness Range | `1–100` | `BrightnessConfig.Config.f73885b` |
| Color Temp Range | `2000 K – 9000 K` | `KelvinConfig.Config.f73942b` (`colorTemType = 1`) |
| Scene Support | Scene V2 + `SubModeScenes` (`0x04`) | `SceneV2SupportChecker.f78210d` |
| White Balance | V1 single-slider (`0xA9 0x06`) | `WhiteBalanceDialog.Q` |

---

## 2. GATT UUIDs & Framing

- **Service UUID**: `00010203-0405-0607-0809-0a0b0c0d1910`
- **Write Characteristic**: `00010203-0405-0607-0809-0a0b0c0d2b11` (write without response)
- **Notify Characteristic**: `00010203-0405-0607-0809-0a0b0c0d2b10`

Every plaintext BLE frame is **20 bytes**:

```text
Byte  0     : proto_type  (0x33 = write command, 0xAA = read query / notification, 0xA3 = multi-packet scene upload, 0xE7 = handshake)
Byte  1     : cmd_type
Bytes 2..18 : payload (0..17 bytes, zero-padded)
Byte  19    : XOR checksum of bytes [0..18]
```

### Hybrid Encryption (`com.govee.encryp.ble.Safe`)
- Static communication key: `COMM_KEY = b"MakingLifeSmarte"` (`4d616b696e674c696665536d61727465`).
- Bytes `0..15`: AES-128-ECB (`NoPadding`).
- Bytes `16..19`: RC4 PRGA using the same 16-byte key.
- **Handshake (`EncryptionManager` V1 / `Controller4Aes`)**:
  1. Client → Device (**HS1**): `safe_encrypt([0xE7, 0x01, <17 random bytes>, xor], COMM_KEY)`
  2. Device → Client (**HS1 resp**): `safe_decrypt(..., COMM_KEY)` → `[0xE7, 0x01, SK[0..15], ..., xor]`
  3. Client → Device (**HS2**): `safe_encrypt([0xE7, 0x02, <17 random bytes>, xor], COMM_KEY)`
  4. Device → Client (**HS2 echo**): optional echo of HS2.
- All post-handshake frames are encrypted/decrypted with the 16-byte session key `SK`.

---

## 3. Segment Bitmask Encoding (`BleUtils.makeSelectedTwoBytes`)

H6097 has **14 segments** (0-indexed: `0..13`). `BleUtils.W(posSet, z4=true, z7=false)` encodes a 14-bit mask across 2 bytes in **little-endian byte order, LSB-first per byte**:

- `mask = sum(1 << seg_idx for seg_idx in segments)`
- `mask_lo = mask & 0xFF` (segments 0–7; bit 0 = segment 0)
- `mask_hi = (mask >> 8) & 0x3F` (segments 8–13; bit 0 = segment 8)
- **All 14 segments**: `0xFF, 0x3F` (`0x3FFF`)

### Physical Segment Layout (Verified on Live H6097)
Facing the TV, segments `1..14` (0-indexed `0..13`) wrap **clockwise** around the TV starting from the **bottom-left** corner:
- **Segment 1** (`0`) starts at **bottom-left** → climbs **up the left edge** → crosses **left-to-right along the top** → descends **down the right edge** → returns **right-to-left along the bottom**.

---

## 4. Command Reference

### Core Controls
| Feature | APK Class | Write (`0x33`) | Read (`0xAA`) |
|---|---|---|---|
| Keepalive | `ComposeLightHeartController` | — | `AA 36` |
| Power | `ControllerSwitch` | `33 01 <00\|01>` | `AA 01` → `plain[2] != 0` |
| Brightness (`1..100`) | `ControllerBrightness` | `33 04 <1..100>` | `AA 04` → `plain[2]` |
| Current Mode | `ControllerMode` | `33 05 <submode...>` | `AA 05 01` → `plain[2..]` |
| Gradual / Smooth | `ControllerGradual4BleWifi` | `33 A3 <00\|01>` | `AA A3` → `plain[2] == 1` |
| Power-On Memory | `ControllerOnOffMemory` | `33 41 02 <00=Restore\|01=On\|02=Off>` | `AA 41` → `02 <mode>` |

### Color V2 & Segment Control (`cmd = 0x05`, submode `0x15`)
Derived from `com.govee.base2light.pact.newdetail.config.fuc.color.Config` (`version = 0` for `goodsType = 273`) and `Bytes.java`:

1. **RGB Color (Whole Strip or Selected Segments)** (`Bytes.g`):
   ```text
   33 05 15 01 [R] [G] [B] 00 00 00 00 00 [mask_lo] [mask_hi] 00 00 00 00 00 [xor]
   ```
   *(Note: Live H6097 firmware ignores a single `0x15 0x01` packet when all 14 bits `0xFF, 0x3F` are set, even though it ACKs `33 05 00`. Whole-strip RGB and Kelvin writes therefore split cleanly into two frames: segments `0–6` (`7F 00`) + segments `7–13` (`80 3F`). Querying `AA 05 01` while in Color V2 mode returns `AA 05 15 01 00 00 00 ...`.)*

2. **Color Temperature / Kelvin (Whole Strip or Selected Segments)** (`Bytes.A` / `Bytes.p`, `colorTemType = 1`):
   ```text
   33 05 15 01 FF FF FF [K_hi] [K_lo] [approx_R] [approx_G] [approx_B] [mask_lo] [mask_hi] 00 00 00 00 00 [xor]
   ```
   - `K_hi, K_lo`: Big-endian 16-bit Kelvin (`2000..9000`).
   - `approx_R/G/B`: Lookup from `Constant.Y1` Kelvin→RGB table.

3. **Per-Segment Relative Brightness (Bitmask)** (`Bytes.E`):
   ```text
   33 05 15 02 [brightness 0..100] [mask_lo] [mask_hi] 00 ... [xor]
   ```

4. **Batch All-14-Segments Relative Brightness** (`Bytes.D`):
   ```text
   33 05 15 03 [b0] [b1] ... [b13] 00 [xor]
   ```

### Video Mode (`cmd = 0x05`, submode `0x00`) & Extensions (`0xA9`, `0xAE`)
Verified against live H6097 hardware (`SubModeVideoH605CV1` / `VideoVmHdmi.M`):

| Feature | APK Class | Write (`0x33`) | Read (`0xAA`) |
|---|---|---|---|
| Video Mode | `SubModeVideoH605CV1` | `33 05 00 <content: 0=Movie, 1=Game> <area: 8=Part, 9=All> <saturation 1..100> <sound_fx: 0\|1> 02 <sound_sens 0..100>` | `AA 05 01` |
| Video Whole Rel. Brightness (`1..100`) | `VideoModeParamsController` | `33 A9 02 01 <1..100>` | `AA A9 02` |
| White Balance V1 (`0..100`) | `WhiteBalanceVmInterface` | `33 A9 06 01 <0..100>` | `AA A9 06` |
| Blank Screen Detection | `BlackScreenController` | `33 A9 0A 06 <en 0\|1> <mode 1\|2> <t_lo> <t_hi> <b_lo> <b_hi>` | `AA A9 0A` |
| Black Border Removal | `BlackBorderRemoveController` | `33 A9 0B 01 <0\|1>` | `AA A9 0B` |
| Side Relative Brightness (L/T/R/B) | `RelativeBrightnessController` | `33 AE 01 04 <left> <top> <right> <bottom> 00 00` | `AA AE 01` |

### Scenes (`0xA3` Multi-Packet Upload + `0x33 0x05 0x04`)
Verified against live H6097 firmware (`MultipleControllerCommV1.makeSendBytesV2`, `MultiNewScenesControllerV1`/`V2`, `SubModeScenes`, and Govee's public H6097 `goodsType=273` catalog of **240 scenes**):

1. **Built-in ROM scenes (`sceneType = 0`, 12 scenes)** — single activation packet:
   ```text
   33 05 04 [scene_id_lo] [scene_id_hi] 00 ... [xor]
   ```
   Examples: `0 = Sunrise`, `1 = Sunset`, `4 = Movie`, `7 = Romantic`, `9 = Candlelight`, `22 = Rainbow`.

2. **Dynamic RGB (`sceneType = 1`, `cmd_type = 0x01`) & RGBIC (`sceneType = 2`, `cmd_type = 0x02`) scenes (228 scenes)** — two-step upload + activate:
   - **Step 1 — Upload effect bytecode via `0xA3` multi-packet V1 frames** (each encrypted with `SK`):
     - Start packet (`0x00`): `A3 00 01 [total_pkts] [cmd_type] [data[0..13]] [xor]`
     - Middle packets (`0x01..N-2`): `A3 [idx] [data[17 bytes]] [xor]`
     - End packet (`0xFF`): `A3 FF [last_chunk (<=17B, zero-padded)] [xor]`
     - Device replies `A3 [cmd_type] 00 ...` on success.
   - **Step 2 — Activate scene ID**:
     - `33 05 04 [scene_id_lo] [scene_id_hi] 00 ... [xor]`
     - Examples: `205 = Meteor`, `215 = Aurora-A`, `2289 = Aurora-B`, `2164 = Racing Game-A`, `2165 = Racing Game-B`.

### Music Mode (`cmd = 0x05`, submode `0x13`)
From `SubModeMusicV2`:
- **Rhythm (`0x03`)**:
  `33 05 13 03 <sens 0..99> <static: 0=dynamic, 1=static> <custom_color: 0=auto, 1=custom> [0x11 R G B]`
- **Energic (`0x05`), Rolling (`0x08`), Spectrum (`0x09`)**:
  `33 05 13 <effect> <sens 0..99> <custom_color: 0=auto, 1=custom> [0x11 R G B]`
- **Beat (`0x49`), Torch (`0x50`), Rainbow Circle (`0x51`)**:
  `33 05 13 <effect> <sens 0..99>`
