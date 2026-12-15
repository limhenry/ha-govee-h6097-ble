"""Unit tests for Govee H6097 pure-Python protocol, framing, kelvin, and scanner.

Compatible with both ``pytest`` and ``python3 -m unittest``.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running tests without installing as a package
PKG_ROOT = (
    Path(__file__).resolve().parent.parent / "custom_components" / "govee_h6097"
)
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from govee.crypto import (
    COMM_KEY,
    _rc4_crypt,
    encrypt_command,
    make_govee_frame,
    make_hs1_frame,
    make_hs2_frame,
    parse_hs1_response,
    safe_decrypt,
    safe_encrypt,
    xor_checksum,
)
from govee.dynamic_scene import (
    CUSTOM_DYNAMIC_SCENE_ID,
    DynamicStyle,
    build_dynamic_scene_payload,
    cmd_custom_dynamic_scene,
)
from govee.kelvin import MAX_KELVIN, MIN_KELVIN, clamp_kelvin, kelvin_to_rgb
from govee.palette import boost_color_for_led, interpolate_palette
from govee.protocol import (
    NotificationType,
    cmd_all_segments_brightness,
    cmd_black_border_remove,
    cmd_black_screen,
    cmd_brightness,
    cmd_color_rgb,
    cmd_color_rgb_frames,
    cmd_color_temp,
    cmd_color_temp_frames,
    cmd_gradual,
    cmd_keepalive,
    cmd_music_mode,
    cmd_power,
    cmd_power_memory,
    cmd_query_brightness,
    cmd_query_mode,
    cmd_query_power,
    cmd_scene,
    cmd_scene_frames,
    cmd_segment_brightness,
    cmd_side_relative_brightness,
    cmd_video_mode,
    cmd_video_saturation,
    cmd_video_sensitivity,
    cmd_video_whole_brightness,
    cmd_white_balance,
    decode_segment_mask,
    encode_segment_mask,
    parse_notification,
)
from govee.scanner import (
    device_info_from_advertisement,
    friendly_name_from_advertisement,
    is_govee_device,
    is_h6097_name,
)
from govee.scenes import (
    MULTI_CMD_SCENE_RGBIC,
    PROTO_MULTI,
    SCENE_BY_NAME,
    build_multi_packet_v1,
)
from govee.state import (
    NUM_SEGMENTS,
    BlankScreenConfig,
    MusicEffect,
    OperatingMode,
    PowerOnMemory,
    SideRelativeBrightness,
    VideoArea,
    VideoContent,
)

try:
    from Crypto.Cipher import AES  # noqa: F401

    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


class _XorBlockCipher:
    """Reversible 16-byte block cipher substitute when pycryptodome is absent."""

    def __init__(self, key: bytes) -> None:
        self._key = key

    def encrypt(self, block: bytes) -> bytes:
        return bytes(a ^ b for a, b in zip(block, self._key))

    def decrypt(self, block: bytes) -> bytes:
        return self.encrypt(block)


class TestKelvinAndScanner(unittest.TestCase):
    def test_kelvin_exact_and_clamped(self) -> None:
        self.assertEqual(clamp_kelvin(1500), MIN_KELVIN)
        self.assertEqual(clamp_kelvin(12000), MAX_KELVIN)
        self.assertEqual(kelvin_to_rgb(2000), (255, 141, 11))
        self.assertEqual(kelvin_to_rgb(6500), (255, 249, 251))
        self.assertEqual(kelvin_to_rgb(9000), (217, 225, 255))
        mid = kelvin_to_rgb(7600)
        self.assertTrue(229 <= mid[0] <= 243)

    def test_scanner_detection(self) -> None:
        self.assertTrue(is_govee_device("GVH60971234", None))
        self.assertTrue(is_govee_device("Govee_H6097_AB12", None))
        self.assertTrue(
            is_govee_device(None, ["00010203-0405-0607-0809-0a0b0c0d1910"])
        )
        self.assertFalse(is_govee_device("SomeOtherLight", []))
        self.assertTrue(is_h6097_name("GVH6097_1234"))
        self.assertFalse(is_h6097_name("GVH6099_1234"))

        info = device_info_from_advertisement("AA:BB:CC:DD:EE:FF", "GVH6097A1", [], -55)
        self.assertIsNotNone(info)
        assert info is not None
        self.assertTrue(info.is_h6097)
        self.assertEqual(
            friendly_name_from_advertisement(None, "AA:BB:CC:DD:EE:FF"),
            "Govee H6097 DDEEFF",
        )


class TestProtocolFrames(unittest.TestCase):
    def _assert_valid_frame(self, frame: bytes) -> None:
        self.assertEqual(len(frame), 20)
        self.assertEqual(frame[19], xor_checksum(frame[:19]))

    def test_rc4_symmetry_and_known_vector(self) -> None:
        # RFC 6229 / standard RC4 test vector: Key="Key", Plaintext="Plaintext"
        ct = _rc4_crypt(b"Plaintext", b"Key")
        self.assertEqual(ct, bytes.fromhex("bbf316e8d940af0ad3"))
        self.assertEqual(_rc4_crypt(ct, b"Key"), b"Plaintext")

    def test_segment_bitmask_14_segments(self) -> None:
        self.assertEqual(NUM_SEGMENTS, 14)
        self.assertEqual(encode_segment_mask(None), bytes([0xFF, 0x3F]))
        self.assertEqual(decode_segment_mask(0xFF, 0x3F), list(range(14)))
        self.assertEqual(encode_segment_mask([0]), bytes([0x01, 0x00]))
        self.assertEqual(encode_segment_mask([8]), bytes([0x00, 0x01]))
        self.assertEqual(encode_segment_mask([13]), bytes([0x00, 0x20]))
        with self.assertRaises(ValueError):
            encode_segment_mask([14])

    def test_core_frames(self) -> None:
        ka = cmd_keepalive()
        self._assert_valid_frame(ka)
        self.assertEqual(ka[:2], bytes([0xAA, 0x36]))
        self.assertEqual(ka[19], 0x9C)

        p_on = cmd_power(True)
        self._assert_valid_frame(p_on)
        self.assertEqual(p_on[:3], bytes([0x33, 0x01, 0x01]))

        br = cmd_brightness(75)
        self._assert_valid_frame(br)
        self.assertEqual(br[:3], bytes([0x33, 0x04, 75]))
        self.assertEqual(cmd_brightness(0)[2], 1)
        self.assertEqual(cmd_brightness(255)[2], 100)

        gr = cmd_gradual(True)
        self._assert_valid_frame(gr)
        self.assertEqual(gr[:3], bytes([0x33, 0xA3, 0x01]))

        pm = cmd_power_memory(PowerOnMemory.STAY_OFF)
        self._assert_valid_frame(pm)
        self.assertEqual(pm[:4], bytes([0x33, 0x41, 0x02, 0x02]))

        self._assert_valid_frame(cmd_query_power())
        self._assert_valid_frame(cmd_query_brightness())
        self._assert_valid_frame(cmd_query_mode())

    def test_color_v2_and_segment_frames(self) -> None:
        # Whole-strip RGB (Bytes.g): 33 05 15 01 R G B 00*5 FF 3F ...
        f = cmd_color_rgb(0x11, 0x22, 0x33)
        self._assert_valid_frame(f)
        self.assertEqual(
            f[:14],
            bytes([0x33, 0x05, 0x15, 0x01, 0x11, 0x22, 0x33, 0, 0, 0, 0, 0, 0xFF, 0x3F]),
        )

        # Single segment 0 + 13 RGB
        fs = cmd_color_rgb(255, 0, 128, segments=[0, 13])
        self._assert_valid_frame(fs)
        self.assertEqual(fs[12:14], bytes([0x01, 0x20]))

        # Color temp 3000K (0x0BB8) with Constant.Y1 approx (255, 185, 105)
        fk = cmd_color_temp(3000)
        self._assert_valid_frame(fk)
        self.assertEqual(
            fk[:14],
            bytes([0x33, 0x05, 0x15, 0x01, 0xFF, 0xFF, 0xFF, 0x0B, 0xB8, 255, 185, 105, 0xFF, 0x3F]),
        )

        # Full-strip Color V2 auto-splits 0xFF 0x3F into 0-6 (7f 00) + 7-13 (80 3f)
        rgb_full = cmd_color_rgb_frames(0, 255, 0)
        self.assertEqual(len(rgb_full), 2)
        self.assertEqual(rgb_full[0][12:14], bytes([0x7F, 0x00]))
        self.assertEqual(rgb_full[1][12:14], bytes([0x80, 0x3F]))
        rgb_part = cmd_color_rgb_frames(0, 255, 0, segments=[0, 1])
        self.assertEqual(len(rgb_part), 1)
        self.assertEqual(rgb_part[0][12:14], bytes([0x03, 0x00]))

        k_full = cmd_color_temp_frames(2700)
        self.assertEqual(len(k_full), 2)
        self.assertEqual(k_full[0][12:14], bytes([0x7F, 0x00]))
        self.assertEqual(k_full[1][12:14], bytes([0x80, 0x3F]))

        # Segment relative brightness (Bytes.E)
        fb = cmd_segment_brightness(60, segments=[0, 1, 2])
        self._assert_valid_frame(fb)
        self.assertEqual(fb[:7], bytes([0x33, 0x05, 0x15, 0x02, 60, 0x07, 0x00]))

        # Batch all-14 segments brightness (Bytes.D)
        levels = list(range(10, 150, 10))
        fall = cmd_all_segments_brightness(levels)
        self._assert_valid_frame(fall)
        self.assertEqual(fall[:4], bytes([0x33, 0x05, 0x15, 0x03]))
        self.assertEqual(list(fall[4:18]), [min(100, x) for x in levels])

    def test_video_scene_music_frames(self) -> None:
        v = cmd_video_mode(
            area=VideoArea.ALL,
            content=VideoContent.GAME,
            saturation=80,
            sound_effects=True,
            sound_sensitivity=65,
        )
        self._assert_valid_frame(v)
        self.assertEqual(v[:9], bytes([0x33, 0x05, 0x00, 1, 9, 80, 1, 2, 65]))

        # Exact live H6097 capture match: Part + Movie + 10% sat + sound off + sens 0
        v_live = cmd_video_mode(
            area=VideoArea.PART,
            content=VideoContent.MOVIE,
            saturation=10,
            sound_effects=False,
            sound_sensitivity=0,
        )
        self.assertEqual(v_live[:9], bytes([0x33, 0x05, 0x00, 0, 8, 10, 0, 2, 0]))

        self.assertEqual(cmd_video_whole_brightness(90)[:5], bytes([0x33, 0xA9, 0x02, 0x01, 90]))
        self.assertEqual(cmd_white_balance(55)[:5], bytes([0x33, 0xA9, 0x06, 0x01, 55]))
        self.assertEqual(cmd_black_border_remove(True)[:5], bytes([0x33, 0xA9, 0x0B, 0x01, 1]))
        self.assertEqual(
            cmd_black_screen(True, mode=2, delay_seconds=30, threshold=120)[:10],
            bytes([0x33, 0xA9, 0x0A, 0x06, 1, 2, 0x1E, 0x00, 0x78, 0x00]),
        )
        self.assertEqual(
            cmd_side_relative_brightness(80, 90, 85, 70)[:8],
            bytes([0x33, 0xAE, 0x01, 0x04, 80, 90, 85, 70]),
        )

        sc = cmd_scene(205)  # Meteor (0x00CD -> LE cd 00, verified live on H6097)
        self._assert_valid_frame(sc)
        self.assertEqual(sc[:5], bytes([0x33, 0x05, 0x04, 0xCD, 0x00]))

        # Built-in ROM scene (Sunrise=0) sends a single 33 05 04 frame
        rom_frames = cmd_scene_frames(0)
        self.assertEqual(len(rom_frames), 1)
        self._assert_valid_frame(rom_frames[0])
        self.assertEqual(rom_frames[0][:5], bytes([0x33, 0x05, 0x04, 0x00, 0x00]))

        # Dynamic RGBIC scene (Aurora-A=215, 70 bytes -> 5 x 0xA3 frames + 1 x 33 05 04)
        self.assertEqual(len(SCENE_BY_NAME), 240)
        aurora_def = SCENE_BY_NAME["Aurora-A"]
        assert aurora_def.effect_bytes is not None
        self.assertEqual(len(aurora_def.effect_bytes), 70)
        dyn_frames = cmd_scene_frames(215)
        self.assertEqual(len(dyn_frames), 6)
        for f in dyn_frames:
            self._assert_valid_frame(f)
        self.assertEqual(dyn_frames[0][:5], bytes([PROTO_MULTI, 0x00, 0x01, 5, MULTI_CMD_SCENE_RGBIC]))
        self.assertEqual(dyn_frames[1][:2], bytes([PROTO_MULTI, 0x01]))
        self.assertEqual(dyn_frames[2][:2], bytes([PROTO_MULTI, 0x02]))
        self.assertEqual(dyn_frames[3][:2], bytes([PROTO_MULTI, 0x03]))
        self.assertEqual(dyn_frames[4][:2], bytes([PROTO_MULTI, 0xFF]))
        self.assertEqual(dyn_frames[5][:5], bytes([0x33, 0x05, 0x04, 215, 0]))
        # Reassemble 0xA3 payload bytes and confirm exact round-trip
        reassembled = (
            dyn_frames[0][5:19]
            + dyn_frames[1][2:19]
            + dyn_frames[2][2:19]
            + dyn_frames[3][2:19]
            + dyn_frames[4][2:7]
        )
        self.assertEqual(reassembled, aurora_def.effect_bytes)

        # Racing Game-A (2164) & Racing Game-B (2165) from official H6097 library
        self.assertEqual(SCENE_BY_NAME["Racing Game-A"].scene_id, 2164)
        self.assertEqual(SCENE_BY_NAME["Racing Game-B"].scene_id, 2165)
        for rid in (2164, 2165):
            rframes = cmd_scene_frames(rid)
            self.assertGreater(len(rframes), 2)
            for f in rframes:
                self._assert_valid_frame(f)

        # Dynamic RGB scene (Halloween-A=110) uses multi_cmd_type=0x01
        hw_frames = cmd_scene_frames(110)
        self.assertEqual(hw_frames[0][4], 0x01)
        self.assertEqual(hw_frames[-1][:5], bytes([0x33, 0x05, 0x04, 110, 0]))

        # Edge cases for build_multi_packet_v1: <=14B (2 pkts) and exact 31B (2 pkts)
        short_pkts = build_multi_packet_v1(0xA3, 0x02, bytes(range(10)))
        self.assertEqual(len(short_pkts), 2)
        self.assertEqual(short_pkts[0][3], 2)
        self.assertEqual(short_pkts[0][5:15], bytes(range(10)))
        self.assertEqual(short_pkts[1][1], 0xFF)
        self.assertEqual(short_pkts[1][2:19], bytes(17))

        exact31_pkts = build_multi_packet_v1(0xA3, 0x02, bytes(range(31)))
        self.assertEqual(len(exact31_pkts), 2)
        self.assertEqual(exact31_pkts[0][3], 2)
        self.assertEqual(exact31_pkts[0][5:19] + exact31_pkts[1][2:19], bytes(range(31)))

        mu = cmd_music_mode(
            effect=MusicEffect.RHYTHM,
            sensitivity=88,
            dynamic=False,
            auto_color=False,
            rgb=(10, 20, 30),
        )
        self._assert_valid_frame(mu)
        self.assertEqual(mu[:11], bytes([0x33, 0x05, 0x13, 3, 88, 1, 1, 0x11, 10, 20, 30]))

    def _run_crypto_and_notifications(self) -> None:
        key = b"\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f\x10"
        plain = cmd_power(True)
        enc = safe_encrypt(plain, key)
        self.assertEqual(len(enc), 20)
        self.assertNotEqual(enc, plain)
        self.assertEqual(safe_decrypt(enc, key), plain)

        hs1 = make_hs1_frame()
        dec_hs1 = safe_decrypt(hs1, COMM_KEY)
        self.assertEqual(dec_hs1[0], 0xE7)
        self.assertEqual(dec_hs1[1], 0x01)
        self.assertEqual(dec_hs1[19], xor_checksum(dec_hs1[:19]))

        hs2 = make_hs2_frame()
        dec_hs2 = safe_decrypt(hs2, COMM_KEY)
        self.assertEqual(dec_hs2[0], 0xE7)
        self.assertEqual(dec_hs2[1], 0x02)

        resp_plain = make_govee_frame(0xE7, 0x01, key)
        resp_enc = safe_encrypt(resp_plain, COMM_KEY)
        self.assertEqual(parse_hs1_response(resp_enc), key)

        sk = b"\xaa" * 16

        # Power read response (0xAA 0x01 0x01)
        p_resp = encrypt_command(sk, make_govee_frame(0xAA, 0x01, bytes([1])))
        parsed = parse_notification(p_resp, sk)
        self.assertEqual(parsed.type, NotificationType.STATE_UPDATE)
        assert parsed.state_update is not None
        self.assertTrue(parsed.state_update.is_on)

        # Heartbeat must NOT overwrite is_on
        hb_resp = encrypt_command(sk, make_govee_frame(0xAA, 0x36, bytes([0, 0])))
        hb = parse_notification(hb_resp, sk)
        self.assertEqual(hb.type, NotificationType.HEARTBEAT)
        assert hb.state_update is not None
        self.assertIsNone(hb.state_update.is_on)

        # Brightness response
        b_resp = encrypt_command(sk, make_govee_frame(0xAA, 0x04, bytes([64])))
        pb = parse_notification(b_resp, sk)
        assert pb.state_update is not None
        self.assertEqual(pb.state_update.brightness, 64)

        # Mode = Video response (exact live H6097 frame: aa 05 00 00 08 0a 00 02 00)
        m_resp = encrypt_command(
            sk, make_govee_frame(0xAA, 0x05, bytes([0x00, 0, 8, 10, 0, 2, 0]))
        )
        pm = parse_notification(m_resp, sk)
        assert pm.state_update is not None
        self.assertEqual(pm.state_update.mode, OperatingMode.VIDEO)
        self.assertEqual(pm.state_update.video_content, VideoContent.MOVIE)
        self.assertEqual(pm.state_update.video_area, VideoArea.PART)
        self.assertEqual(pm.state_update.video_saturation, 10)
        self.assertFalse(pm.state_update.video_sound_effects)
        self.assertEqual(pm.state_update.video_sound_sensitivity, 0)

        # Power-on memory response (exact live H6097 frame: aa 41 02 00)
        mem_resp = encrypt_command(sk, make_govee_frame(0xAA, 0x41, bytes([2, 0])))
        pmem = parse_notification(mem_resp, sk)
        assert pmem.state_update is not None
        self.assertEqual(pmem.state_update.power_on_memory, PowerOnMemory.RESTORE)

        # Blank screen response (exact live H6097 frame: aa a9 0a 06 00 02 1e 00 78 00)
        bs_resp = encrypt_command(
            sk, make_govee_frame(0xAA, 0xA9, bytes([0x0A, 0x06, 0, 2, 0x1E, 0, 0x78, 0]))
        )
        pbs = parse_notification(bs_resp, sk)
        assert pbs.state_update is not None
        self.assertEqual(
            pbs.state_update.video_blank_screen,
            BlankScreenConfig(enabled=False, mode=2, delay_seconds=30, threshold=120),
        )

        # Mode = Color V2 live H6097 summary response (aa 05 15 01 00 00 00 ...)
        # Must report COLOR mode without clobbering rgb to (0, 0, 0).
        c0_resp = encrypt_command(sk, make_govee_frame(0xAA, 0x05, bytes([0x15, 0x01, 0, 0, 0])))
        pc0 = parse_notification(c0_resp, sk)
        assert pc0.state_update is not None
        self.assertEqual(pc0.state_update.mode, OperatingMode.COLOR)
        self.assertIsNone(pc0.state_update.rgb)
        self.assertIsNone(pc0.state_update.color_temp_kelvin)

        # Mode = Color V2 Kelvin response
        k_resp = encrypt_command(
            sk, make_govee_frame(0xAA, 0x05, bytes([0x15, 0x01, 0xFF, 0xFF, 0xFF, 0x0F, 0xA0]))
        )
        pk = parse_notification(k_resp, sk)
        assert pk.state_update is not None
        self.assertEqual(pk.state_update.mode, OperatingMode.COLOR)
        self.assertEqual(pk.state_update.color_temp_kelvin, 4000)

        # Multi-packet 0xA3 ACK response
        ack_resp = encrypt_command(sk, make_govee_frame(0xA3, 0x02, bytes([0x00])))
        pack = parse_notification(ack_resp, sk)
        self.assertEqual(pack.type, NotificationType.MULTI_ACK)

        # Custom Media Art dynamic scene readback (scene_id = 401 -> LE 0x91 0x01)
        sc401_resp = encrypt_command(
            sk,
            make_govee_frame(
                0xAA,
                0x05,
                bytes([0x04, CUSTOM_DYNAMIC_SCENE_ID & 0xFF, (CUSTOM_DYNAMIC_SCENE_ID >> 8) & 0xFF]),
            ),
        )
        psc401 = parse_notification(sc401_resp, sk)
        assert psc401.state_update is not None
        self.assertEqual(psc401.state_update.mode, OperatingMode.SCENE)
        self.assertEqual(psc401.state_update.scene_id, CUSTOM_DYNAMIC_SCENE_ID)
        self.assertEqual(OperatingMode.MEDIA_ART.value, "media_art")

        # Side relative brightness response
        s_resp = encrypt_command(
            sk, make_govee_frame(0xAA, 0xAE, bytes([0x01, 0x04, 50, 60, 70, 80]))
        )
        ps = parse_notification(s_resp, sk)
        assert ps.state_update is not None
        self.assertEqual(
            ps.state_update.video_side_brightness,
            SideRelativeBrightness(left=50, top=60, right=70, bottom=80),
        )

    def test_notifications_and_handshake_logic(self) -> None:
        if HAS_CRYPTO:
            self._run_crypto_and_notifications()
        else:
            with mock.patch("govee.crypto._new_aes_ecb", side_effect=_XorBlockCipher):
                self._run_crypto_and_notifications()

    def test_custom_dynamic_scene_and_palette(self) -> None:
        palette = [(255, 20, 147), (120, 0, 255), (0, 200, 255)]
        for style in (
            DynamicStyle.AURORA,
            DynamicStyle.FLOW,
            DynamicStyle.WAVE,
            DynamicStyle.BREATHE,
        ):
            payload = build_dynamic_scene_payload(palette, style=style, speed=60)
            # Validate ParamsV2 layer structure matches exact byte length
            num_layers = payload[0]
            self.assertEqual(num_layers, 2 if style == DynamicStyle.AURORA else 1)
            pos = 1
            for _ in range(num_layers):
                llen = payload[pos]
                pos += 1 + llen
            self.assertEqual(pos, len(payload))

            frames = cmd_custom_dynamic_scene(palette, style=style, speed=60)
            self.assertGreaterEqual(len(frames), 3)
            for f in frames:
                self._assert_valid_frame(f)
            self.assertEqual(frames[0][0], PROTO_MULTI)
            self.assertEqual(frames[0][4], MULTI_CMD_SCENE_RGBIC)
            self.assertEqual(frames[-2][1], 0xFF)
            self.assertEqual(
                frames[-1][:5],
                bytes(
                    [
                        0x33,
                        0x05,
                        0x04,
                        CUSTOM_DYNAMIC_SCENE_ID & 0xFF,
                        (CUSTOM_DYNAMIC_SCENE_ID >> 8) & 0xFF,
                    ]
                ),
            )

        # Static 14-segment palette interpolation
        spread = interpolate_palette(palette, 14)
        self.assertEqual(len(spread), 14)
        self.assertEqual(spread[0], palette[0])

        # LED gamma boost deepens pastel channels while preserving neutral grey/white
        boosted_coral = boost_color_for_led((235, 106, 124))
        self.assertGreater(boosted_coral[0], 230)
        self.assertLess(boosted_coral[1], 70)
        boosted_white = boost_color_for_led((240, 240, 240))
        self.assertEqual(boosted_white[0], boosted_white[1])
        self.assertEqual(boosted_white[1], boosted_white[2])


if __name__ == "__main__":
    unittest.main()
