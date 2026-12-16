"""零知识端到端加密（E2EE）模块 — Python 标准库实现，与浏览器 Web Crypto API 100% 互通。

方案：Encrypt-then-MAC（AEAD）
  - 主密钥 K：32 字节随机密钥（通过 URL #fragment 传给手机，永不发往任何服务器）
  - 派生密钥：
      enc_key = SHA256(K || b"aos-enc-v1")
      mac_key = SHA256(K || b"aos-mac-v1")
  - 每次加密生成 16 字节随机 nonce
  - 密钥流：keystream = SHA256(enc_key || nonce || counter_u32_be) 逐块异或明文
  - 认证标签：tag = HMAC-SHA256(mac_key, b"aos-v1" || nonce || ciphertext)
  - 密文格式（JSON）：{"v": 1, "n": base64url(nonce), "c": base64url(ct), "t": base64url(tag)}

零外部依赖，代码不足 80 行，便于社区安全审计。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
from typing import Any


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def generate_key() -> str:
    """生成 256-bit 随机主密钥（base64url 编码）。"""
    return b64u_encode(secrets.token_bytes(32))


def _derive(master_b64: str) -> tuple[bytes, bytes]:
    k = b64u_decode(master_b64)
    if len(k) != 32:
        raise ValueError("E2EE key must be 32 bytes")
    enc_key = hashlib.sha256(k + b"aos-enc-v1").digest()
    mac_key = hashlib.sha256(k + b"aos-mac-v1").digest()
    return enc_key, mac_key


def _xor_stream(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    n = len(data)
    counter = 0
    pos = 0
    while pos < n:
        block = hashlib.sha256(enc_key + nonce + struct.pack(">I", counter)).digest()
        chunk = min(32, n - pos)
        for i in range(chunk):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += chunk
        counter += 1
    return bytes(out)


def encrypt_json(obj: Any, master_b64: str) -> str:
    """将 JSON 对象加密为密文信封字符串。"""
    enc_key, mac_key = _derive(master_b64)
    plain = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    nonce = secrets.token_bytes(16)
    ct = _xor_stream(enc_key, nonce, plain)
    tag = hmac.new(mac_key, b"aos-v1" + nonce + ct, hashlib.sha256).digest()
    return json.dumps({"v": 1, "n": b64u_encode(nonce), "c": b64u_encode(ct), "t": b64u_encode(tag)},
                      separators=(",", ":"))


def decrypt_json(envelope_str: str, master_b64: str) -> Any:
    """验证 MAC 并解密密文信封；若密钥错误或密文被篡改则抛出 ValueError。"""
    enc_key, mac_key = _derive(master_b64)
    env = json.loads(envelope_str)
    if env.get("v") != 1:
        raise ValueError("unsupported envelope version")
    nonce = b64u_decode(env["n"])
    ct = b64u_decode(env["c"])
    tag = b64u_decode(env["t"])
    expected = hmac.new(mac_key, b"aos-v1" + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("E2EE authentication failed: invalid key or tampered message")
    plain = _xor_stream(enc_key, nonce, ct)
    return json.loads(plain.decode("utf-8"))
