"""E2EE 加密互通测试（Python ↔ Node Web Crypto API）+ 多 Agent 适配器测试 + 本地 WS 中继端到端测试。"""

import base64
import hashlib
import json
import socket
import struct
import subprocess
import threading
import time
import unittest

from aos import adapters, crypto, relay


class CryptoAndInteropTest(unittest.TestCase):
    def test_roundtrip_and_tamper_detection(self):
        key = crypto.generate_key()
        payload = {"type": "state", "zh": "重构支付模块", "cards": [{"id": "abc", "risk": "high"}]}
        env = crypto.encrypt_json(payload, key)
        # 密文中绝不能出现明文关键字
        self.assertNotIn("重构支付模块", env)
        self.assertNotIn("high", env)
        self.assertEqual(crypto.decrypt_json(env, key), payload)

        # 错误密钥必须拒绝
        with self.assertRaises(ValueError):
            crypto.decrypt_json(env, crypto.generate_key())

        # 篡改密文必须触发 MAC 校验失败
        d = json.loads(env)
        d["c"] = ("A" if d["c"][0] != "A" else "B") + d["c"][1:]
        with self.assertRaises(ValueError):
            crypto.decrypt_json(json.dumps(d), key)

    def test_python_and_webcrypto_interop(self):
        """验证 aos/crypto.py 与 remote.html 的 Web Crypto API 实现字节级 100% 互通。"""
        key = crypto.generate_key()
        py_msg = {"hello": "世界", "action": "approve", "n": 42}
        py_env = crypto.encrypt_json(py_msg, key)

        js = r"""
const { webcrypto } = require("crypto");
const subtle = webcrypto.subtle;
const enc = new TextEncoder(), dec = new TextDecoder();
const b64uEnc = u8 => Buffer.from(u8).toString("base64url");
const b64uDec = s => new Uint8Array(Buffer.from(s, "base64url"));
const concat = (...a) => { const o = new Uint8Array(a.reduce((x,y)=>x+y.length,0)); let p=0; for(const x of a){o.set(x,p);p+=x.length;} return o; };
async function derive(kB64){
  const k = b64uDec(kB64);
  const encKey = new Uint8Array(await subtle.digest("SHA-256", concat(k, enc.encode("aos-enc-v1"))));
  const macRaw = new Uint8Array(await subtle.digest("SHA-256", concat(k, enc.encode("aos-mac-v1"))));
  const macKey = await subtle.importKey("raw", macRaw, {name:"HMAC", hash:"SHA-256"}, false, ["sign","verify"]);
  return {encKey, macKey};
}
async function xorStream(encKey, nonce, data){
  const out = new Uint8Array(data.length), ctr = new Uint8Array(4), dv = new DataView(ctr.buffer);
  for(let pos=0, c=0; pos<data.length; pos+=32, c++){
    dv.setUint32(0, c, false);
    const blk = new Uint8Array(await subtle.digest("SHA-256", concat(encKey, nonce, ctr)));
    for(let i=0;i<Math.min(32, data.length-pos);i++) out[pos+i] = data[pos+i] ^ blk[i];
  }
  return out;
}
(async () => {
  const {key, pyEnv} = JSON.parse(process.argv[1]);
  const keys = await derive(key);
  const env = JSON.parse(pyEnv);
  const nonce = b64uDec(env.n), ct = b64uDec(env.c), tag = b64uDec(env.t);
  const ok = await subtle.verify("HMAC", keys.macKey, tag, concat(enc.encode("aos-v1"), nonce, ct));
  if (!ok) throw new Error("verify failed");
  const decoded = JSON.parse(dec.decode(await xorStream(keys.encKey, nonce, ct)));

  // 再由 JS 加密回传 Python 验证
  const reply = {from: "mobile-webcrypto", choice: "A", ok: true};
  const n2 = webcrypto.getRandomValues(new Uint8Array(16));
  const c2 = await xorStream(keys.encKey, n2, enc.encode(JSON.stringify(reply)));
  const t2 = new Uint8Array(await subtle.sign("HMAC", keys.macKey, concat(enc.encode("aos-v1"), n2, c2)));
  console.log(JSON.stringify({decoded, jsEnv: JSON.stringify({v:1, n:b64uEnc(n2), c:b64uEnc(c2), t:b64uEnc(t2)})}));
})();
"""
        r = subprocess.run(["node", "-e", js, json.dumps({"key": key, "pyEnv": py_env})],
                           capture_output=True, text=True, check=True)
        out = json.loads(r.stdout)
        self.assertEqual(out["decoded"], py_msg)
        back = crypto.decrypt_json(out["jsEnv"], key)
        self.assertEqual(back, {"from": "mobile-webcrypto", "choice": "A", "ok": True})


class AdaptersTest(unittest.TestCase):
    def test_match_and_cost_parsing(self):
        a = adapters.match_adapter(["/usr/local/bin/claude", "--dangerously"])
        self.assertEqual(a.id, "claude-code")
        self.assertAlmostEqual(adapters.parse_cost_usd("Total cost: $1.42", a), 1.42)
        self.assertAlmostEqual(adapters.parse_cost_usd("Tokens: 18.5k sent. Cost: $0.38 session"), 0.38)
        self.assertEqual(adapters.parse_tokens("Usage: 24.5k tokens"), 24500)
        self.assertEqual(adapters.match_adapter(["my-custom-bot"]).id, "generic")


class MockWSRelayTest(unittest.TestCase):
    def test_simple_ws_e2ee_roundtrip(self):
        """启动一个进程内 RFC 6455 WS 回显服务器，验证 SimpleWS 握手、掩码帧收发与 E2EE 往返。"""
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        srv.listen(1)

        key = crypto.generate_key()
        server_saw = []

        def handle():
            conn, _ = srv.accept()
            req = conn.recv(4096).decode("ascii")
            ws_key = [l.split(":", 1)[1].strip() for l in req.splitlines() if l.lower().startswith("sec-websocket-key:")][0]
            accept = base64.b64encode(hashlib.sha1((ws_key + relay._WS_GUID).encode()).digest()).decode("ascii")
            conn.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
            # 读客户端掩码帧
            b1, b2 = conn.recv(2)
            ln = b2 & 0x7F
            if ln == 126:
                (ln,) = struct.unpack("!H", conn.recv(2))
            mask = conn.recv(4)
            data = bytearray()
            while len(data) < ln:
                data.extend(conn.recv(ln - len(data)))
            plain = bytes(data[i] ^ mask[i & 3] for i in range(ln))
            server_saw.append(plain.decode())
            # 原样以服务端未掩码帧回传
            hdr = bytearray([0x81])
            if len(plain) < 126:
                hdr.append(len(plain))
            else:
                hdr.append(126)
                hdr.extend(struct.pack("!H", len(plain)))
            conn.sendall(bytes(hdr) + plain)
            conn.close()
            srv.close()

        t = threading.Thread(target=handle, daemon=True)
        t.start()

        ws = relay.SimpleWS(f"ws://127.0.0.1:{port}/room/testroom123456?role=host")
        env = crypto.encrypt_json({"secret": "支付核心代码"}, key)
        ws.send_text(env)
        got = ws.recv_text()
        ws.close()
        t.join(timeout=3)

        # 中继服务器只看到密文，看不到明文
        self.assertTrue(server_saw)
        self.assertNotIn("支付核心代码", server_saw[0])
        # 客户端成功解密
        self.assertEqual(crypto.decrypt_json(got, key), {"secret": "支付核心代码"})


if __name__ == "__main__":
    unittest.main()
