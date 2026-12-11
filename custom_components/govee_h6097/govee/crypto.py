"""Cryptographic primitives and 20-byte framing for Govee BLE V1 protocol.

Reverse-engineered from:
  - com.govee.encryp.ble.Safe (AES-128-ECB + RC4 hybrid)
  - com.govee.encryp.ble.Controller4Aes (HS1/HS2 handshake & XOR checksum)
  - com.govee.base2kt.utils.BleUtils (20-byte frame builder)

Zero Home Assistant dependencies.
"""

from __future__ import annotations

import logging
import os
from typing import Any

_LOGGER = logging.getLogger(__name__)


def _new_aes_ecb(key: bytes) -> Any:
    """Create an AES-128-ECB cipher via pycryptodome (lazy import for testability)."""
    from Crypto.Cipher import AES as _AES  # type: ignore[import-untyped]

    return _AES.new(key, _AES.MODE_ECB)

# Primary Govee GATT UUIDs
SERVICE_UUID = "00010203-0405-0607-0809-0a0b0c0d1910"
WRITE_UUID = "00010203-0405-0607-0809-0a0b0c0d2b11"
NOTIFY_UUID = "00010203-0405-0607-0809-0a0b0c0d2b10"

# Static 16-byte communication key (b"MakingLifeSmarte")
COMM_KEY: bytes = bytes.fromhex("4d616b696e674c696665536d61727465")

# Protocol header bytes
PROTO_WRITE = 0x33
PROTO_READ = 0xAA
PROTO_HANDSHAKE = 0xE7


def _rc4_init(key: bytes) -> list[int]:
    """RC4 Key Scheduling Algorithm (KSA) — mirrors Safe.Companion.f()."""
    s = list(range(256))
    j = 0
    key_len = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % key_len]) & 0xFF
        s[i], s[j] = s[j], s[i]
    return s


def _rc4_crypt(data: bytes, key: bytes) -> bytes:
    """RC4 PRGA (symmetric encrypt/decrypt) — mirrors Safe.Companion.g()."""
    s = _rc4_init(key)
    out = bytearray(len(data))
    i = j = 0
    for idx, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[idx] = s[(s[i] + s[j]) & 0xFF] ^ b
    return bytes(out)


def safe_encrypt(data: bytes, key: bytes) -> bytes:
    """Encrypt a frame using Govee's AES-128-ECB + RC4 tail hybrid."""
    if len(key) != 16:
        raise ValueError(f"Key must be 16 bytes, got {len(key)}")
    n_blocks, remainder = divmod(len(data), 16)
    result = bytearray()
    cipher = _new_aes_ecb(key)
    for i in range(n_blocks):
        result.extend(cipher.encrypt(data[i * 16 : (i + 1) * 16]))
    if remainder:
        result.extend(_rc4_crypt(data[n_blocks * 16 :], key))
    return bytes(result)


def safe_decrypt(data: bytes, key: bytes) -> bytes:
    """Decrypt a frame using Govee's AES-128-ECB + RC4 tail hybrid."""
    if len(key) != 16:
        raise ValueError(f"Key must be 16 bytes, got {len(key)}")
    n_blocks, remainder = divmod(len(data), 16)
    result = bytearray()
    cipher = _new_aes_ecb(key)
    for i in range(n_blocks):
        result.extend(cipher.decrypt(data[i * 16 : (i + 1) * 16]))
    if remainder:
        result.extend(_rc4_crypt(data[n_blocks * 16 :], key))
    return bytes(result)


def xor_checksum(data: bytes) -> int:
    """Compute single-byte XOR checksum over data."""
    acc = 0
    for b in data:
        acc ^= b
    return acc


def make_govee_frame(proto_type: int, cmd_type: int, payload: bytes = b"") -> bytes:
    """Build a 20-byte plaintext Govee BLE frame.

    Layout: [proto_type, cmd_type, payload (zero-padded to 17 bytes), xor]
    """
    if len(payload) > 17:
        raise ValueError(f"Govee frame payload max is 17 bytes, got {len(payload)}")
    frame = bytearray(20)
    frame[0] = proto_type & 0xFF
    frame[1] = cmd_type & 0xFF
    frame[2 : 2 + len(payload)] = payload
    frame[19] = xor_checksum(bytes(frame[:19]))
    return bytes(frame)


def make_hs1_frame() -> bytes:
    """Build encrypted HS1 (session-key request) frame."""
    plain = bytearray(20)
    plain[0] = PROTO_HANDSHAKE
    plain[1] = 0x01
    plain[2:19] = os.urandom(17)
    plain[19] = xor_checksum(bytes(plain[:19]))
    return safe_encrypt(bytes(plain), COMM_KEY)


def parse_hs1_response(data: bytes) -> bytes | None:
    """Decrypt an HS1 response and extract the 16-byte session key."""
    if len(data) < 20:
        _LOGGER.error("HS1 response too short: %d bytes", len(data))
        return None
    decrypted = safe_decrypt(data[:20], COMM_KEY)
    if decrypted[0] != PROTO_HANDSHAKE or decrypted[1] != 0x01:
        _LOGGER.warning(
            "Unexpected HS1 header: 0x%02x 0x%02x", decrypted[0], decrypted[1]
        )
        return None
    expected = xor_checksum(decrypted[:19])
    if decrypted[19] != expected:
        _LOGGER.warning(
            "HS1 checksum mismatch (got 0x%02x, expected 0x%02x) – continuing",
            decrypted[19],
            expected,
        )
    return bytes(decrypted[2:18])


def make_hs2_frame() -> bytes:
    """Build encrypted HS2 (session confirmation) frame."""
    plain = bytearray(20)
    plain[0] = PROTO_HANDSHAKE
    plain[1] = 0x02
    plain[2:19] = os.urandom(17)
    plain[19] = xor_checksum(bytes(plain[:19]))
    return safe_encrypt(bytes(plain), COMM_KEY)


def encrypt_command(session_key: bytes, plain_frame: bytes) -> bytes:
    """Encrypt a 20-byte plaintext command frame with the active session key."""
    if len(plain_frame) != 20:
        raise ValueError(f"Frame must be 20 bytes, got {len(plain_frame)}")
    return safe_encrypt(plain_frame, session_key)
