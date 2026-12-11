"""Official Govee H6097 scene catalog & 0xA3 multi-packet framing.

Uses the complete 240-scene H6097 (goodsType=273) library from Govee's public
light-effect catalog (`scenes_data.py`), paired with the 0xA3 multi-packet V1
uploader reverse-engineered from Govee Home APK v7.3.15
(`com.govee.base2light.ble.comm.MultipleControllerCommV1.makeSendBytesV2`).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from .crypto import xor_checksum
from .scenes_data import H6097_SCENES_RAW

PROTO_MULTI = 0xA3
MULTI_CMD_SCENE_RGB = 0x01
MULTI_CMD_SCENE_RGBIC = 0x02


@dataclass(frozen=True)
class SceneDefinition:
    """A single built-in ROM or dynamic RGB/RGBIC scene for H6097."""

    name: str
    scene_id: int
    effect_b64: str | None = None
    multi_cmd_type: int = MULTI_CMD_SCENE_RGBIC
    category: str = ""

    @property
    def effect_bytes(self) -> bytes | None:
        if not self.effect_b64:
            return None
        return base64.b64decode(self.effect_b64)


def build_multi_packet_v1(
    pro_type: int,
    cmd_type: int,
    payload: bytes,
) -> list[bytes]:
    """Split a variable-length payload into 20-byte Govee multi-packet V1 frames.

    Mirrors MultipleControllerCommV1.makeSendBytesV1 -> makeSendBytesV2 with a
    single command byte (`commBytes = [cmd_type]`):
      - Packet 0   (0x00): [proType, 0x00, 0x01, total_pkts, cmdType, data[0..13], xor]
      - Packet 1.. (0x01..): [proType, idx, data[17 bytes], xor]
      - End packet (0xFF): [proType, 0xFF, last_chunk (<=17 bytes, zero-padded), xor]
    """
    length = len(payload)
    first_cap = 14  # bytes 5..18 inclusive

    start = bytearray(20)
    start[0] = pro_type & 0xFF
    start[1] = 0x00
    start[2] = 0x01
    start[4] = cmd_type & 0xFF

    end = bytearray(20)
    end[0] = pro_type & 0xFF
    end[1] = 0xFF

    middle: list[bytes] = []

    if length <= first_cap:
        start[3] = 2
        start[5 : 5 + length] = payload
    else:
        start[5:19] = payload[:first_cap]
        remaining = length - first_cap
        rem_mod = remaining % 17
        num_extra = (remaining // 17) + (1 if rem_mod > 0 else 0)
        last_len = 17 if rem_mod == 0 else rem_mod
        start[3] = (num_extra + 1) & 0xFF

        offset = first_cap
        for pkt_idx in range(1, num_extra + 1):
            is_last = pkt_idx == num_extra
            chunk_len = last_len if is_last else 17
            chunk = payload[offset : offset + chunk_len]
            offset += chunk_len
            if is_last:
                end[2 : 2 + chunk_len] = chunk
            else:
                mid = bytearray(20)
                mid[0] = pro_type & 0xFF
                mid[1] = pkt_idx & 0xFF
                mid[2 : 2 + chunk_len] = chunk
                mid[19] = xor_checksum(mid[:19])
                middle.append(bytes(mid))

    start[19] = xor_checksum(start[:19])
    end[19] = xor_checksum(end[:19])

    return [bytes(start), *middle, bytes(end)]


SCENES: tuple[SceneDefinition, ...] = tuple(
    SceneDefinition(
        name=name,
        category=category,
        scene_id=scene_id,
        effect_b64=effect_b64,
        multi_cmd_type=(
            MULTI_CMD_SCENE_RGB if scene_type == 1 else MULTI_CMD_SCENE_RGBIC
        ),
    )
    for name, category, scene_id, scene_type, effect_b64 in H6097_SCENES_RAW
)

SCENE_BY_ID: dict[int, SceneDefinition] = {s.scene_id: s for s in SCENES}
SCENE_BY_NAME: dict[str, SceneDefinition] = {s.name: s for s in SCENES}
SCENE_CATALOG: dict[str, int] = {s.name: s.scene_id for s in SCENES}
SCENE_ID_TO_NAME: dict[int, str] = {s.scene_id: s.name for s in SCENES}
