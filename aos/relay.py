"""零依赖 RFC 6455 WebSocket 客户端 + E2EE 中继桥接器。

用途：
  `aos dash --relay wss://attention-os-relay.<you>.workers.dev`
  启动后，本机每 1 秒将驾驶舱状态用端到端密钥加密推给中继；
  手机在世界任何角落通过加密通道发回决策指令，本机解密后立刻注入对应 Agent 终端。
  中继服务器全程只能看到乱码密文。
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import socket
import ssl
import struct
import threading
import time
from typing import Callable
from urllib.parse import urlparse

from . import crypto, store

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _open_socket(host: str, port: int, timeout: float) -> socket.socket:
    """支持直连与标准 HTTP CONNECT 代理（HTTPS_PROXY / https_proxy / HTTP_PROXY）。"""
    proxy = None
    if host not in ("127.0.0.1", "localhost", "::1"):
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or os.environ.get("HTTP_PROXY")
    if not proxy:
        return socket.create_connection((host, port), timeout=timeout)
    pu = urlparse(proxy if "://" in proxy else f"http://{proxy}")
    if pu.scheme not in ("http", "https"):
        return socket.create_connection((host, port), timeout=timeout)
    sock = socket.create_connection((pu.hostname or "127.0.0.1", pu.port or 8080), timeout=timeout)
    req = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n"
    sock.sendall(req.encode("ascii"))
    resp = b""
    while b"\r\n\r\n" not in resp:
        c = sock.recv(4096)
        if not c:
            raise ConnectionError("proxy CONNECT closed")
        resp += c
    if b" 200 " not in resp.split(b"\r\n", 1)[0]:
        raise ConnectionError(f"proxy CONNECT failed: {resp[:120]!r}")
    return sock


class SimpleWS:
    """极简 RFC 6455 文本 WebSocket 客户端（支持 ws:// 与 wss://，零外部依赖）。"""

    def __init__(self, url: str, timeout: float = 10.0):
        u = urlparse(url)
        if u.scheme not in ("ws", "wss"):
            raise ValueError(f"unsupported scheme: {u.scheme}")
        host = u.hostname or "127.0.0.1"
        port = u.port or (443 if u.scheme == "wss" else 80)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")

        raw = _open_socket(host, port, timeout)
        if u.scheme == "wss":
            ctx = ssl.create_default_context()
            self.sock = ctx.wrap_socket(raw, server_hostname=host)
        else:
            self.sock = raw
        self.sock.settimeout(timeout)

        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))

        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake failed: EOF")
            resp += chunk
        header_block, self._buf = resp.split(b"\r\n\r\n", 1)
        if b"101 " not in header_block.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"WebSocket handshake rejected: {header_block[:120]!r}")
        expected_accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode()).digest()).decode("ascii")
        if expected_accept.encode("ascii") not in header_block:
            raise ConnectionError("WebSocket handshake invalid Sec-WebSocket-Accept")
        self._lock = threading.Lock()
        self.closed = False

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("WebSocket closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = secrets.token_bytes(4)
        length = len(payload)
        hdr = bytearray([0x80 | opcode])
        if length < 126:
            hdr.append(0x80 | length)
        elif length < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", length))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", length))
        hdr.extend(mask)
        masked = bytes(payload[i] ^ mask[i & 3] for i in range(length))
        with self._lock:
            self.sock.sendall(bytes(hdr) + masked)

    def recv_text(self) -> str | None:
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._recv_exact(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._recv_exact(8))
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(payload[i] ^ mask[i & 3] for i in range(length))
            if opcode == 0x8:  # close
                self.close()
                return None
            if opcode == 0x9:  # ping -> pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x1:  # text
                return payload.decode("utf-8")

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


def get_relay_credentials() -> tuple[str, str]:
    """返回持久化的 (room_id, e2ee_master_key_b64)，权限 0600。"""
    p = store.home() / "relay_creds.json"
    if p.exists():
        import json
        d = json.loads(p.read_text(encoding="utf-8"))
        return d["room"], d["key"]
    import json
    room = secrets.token_urlsafe(14).replace("-", "a").replace("_", "b")[:18]
    key = crypto.generate_key()
    p.write_text(json.dumps({"room": room, "key": key}), encoding="utf-8")
    os.chmod(p, 0o600)
    return room, key


class RelayBridge:
    """后台线程：自动重连中继，推送加密状态，接收并解密手机决策指令。"""

    def __init__(self, relay_base: str, get_state: Callable[[], dict], on_action: Callable[[dict], dict]):
        self.relay_base = relay_base.rstrip("/")
        self.room, self.key = get_relay_credentials()
        self.get_state = get_state
        self.on_action = on_action
        self.stop_event = threading.Event()
        self.connected = False
        self._thread: threading.Thread | None = None

    def host_ws_url(self) -> str:
        return f"{self.relay_base}/room/{self.room}?role=host"

    def mobile_params(self) -> dict[str, str]:
        return {"relay": self.relay_base, "room": self.room, "key": self.key}

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def _run(self) -> None:
        while not self.stop_event.is_set():
            ws = None
            try:
                ws = SimpleWS(self.host_ws_url(), timeout=8.0)
                self.connected = True
                ws.sock.settimeout(None)
                rx = threading.Thread(target=self._recv_loop, args=(ws,), daemon=True)
                rx.start()
                while not self.stop_event.is_set() and not ws.closed:
                    state = self.get_state()
                    env = crypto.encrypt_json({"type": "state", "data": state}, self.key)
                    ws.send_text(env)
                    self.stop_event.wait(1.0)
            except Exception:
                self.connected = False
                if ws:
                    ws.close()
                self.stop_event.wait(3.0)
        self.connected = False

    def _recv_loop(self, ws: SimpleWS) -> None:
        try:
            while not self.stop_event.is_set() and not ws.closed:
                raw = ws.recv_text()
                if raw is None:
                    break
                try:
                    msg = crypto.decrypt_json(raw, self.key)
                except Exception:
                    continue  # 密钥不匹配或篡改密文直接丢弃
                if msg.get("type") == "act" and isinstance(msg.get("data"), dict):
                    self.on_action(msg["data"])
                    # 收到动作后立即推一帧最新状态，让手机端毫秒级响应
                    env = crypto.encrypt_json({"type": "state", "data": self.get_state()}, self.key)
                    ws.send_text(env)
        except Exception:
            ws.close()
