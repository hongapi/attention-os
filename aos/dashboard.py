"""Decision Surface · 本地 / 局域网 Web 驾驶舱。

- 本机访问（127.0.0.1）免令牌；
- 局域网访问（手机）必须携带令牌：http://<ip>:<port>/?t=<token>
- 零依赖：Python 标准库 http.server。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import relay as relay_mod, store, taste

DEFAULT_RELAY = os.environ.get("AOS_RELAY", "wss://attention-os-73a.pages.dev")
DEFAULT_REMOTE_SITE = os.environ.get("AOS_REMOTE_SITE", "https://attention-os-73a.pages.dev").rstrip("/")

WEB_DIR = Path(__file__).parent / "web"
WEB = WEB_DIR / "index.html"
SECURITY_DIR = Path(__file__).parent.parent / "security"


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def brief() -> dict:
    sessions = store.list_sessions()
    decisions = store.read_decisions(1000)
    today = time.time() - 86400
    return {
        "sessions": len(sessions),
        "running": sum(s["state"] == "running" for s in sessions),
        "need_you": sum(len(s.get("cards", [])) for s in sessions),
        "done": sum(s["state"] == "done" for s in sessions),
        "failed": sum(s["state"] in ("failed", "lost") for s in sessions),
        "waited_sec": round(sum(s.get("waited_sec", 0) for s in sessions), 1),
        "cost_usd": round(sum(s.get("cost_usd", 0.0) for s in sessions), 4),
        "decisions_24h": sum(d.get("ts", 0) > today for d in decisions),
        "remote_decisions_24h": sum(d.get("ts", 0) > today and d.get("source") == "remote" for d in decisions),
    }


class Handler(BaseHTTPRequestHandler):
    token = ""
    lan_enabled = False
    listen_port = 7788
    relay_bridge: relay_mod.RelayBridge | None = None

    def log_message(self, *a):  # 静音
        pass

    def _authed(self) -> bool:
        if self.client_address[0] in ("127.0.0.1", "::1"):
            return True
        q = parse_qs(urlparse(self.path).query)
        if q.get("t", [""])[0] == self.token:
            return True
        return self.headers.get("X-AOS-Token") == self.token

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._authed():
            return self._json({"error": "unauthorized"}, 401)
        path = urlparse(self.path).path
        if path == "/":
            body = WEB.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/manifest.json":
            body = (WEB_DIR / "manifest.json").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/sw.js":
            body = (WEB_DIR / "sw.js").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/remote.html":
            body = (WEB_DIR / "remote.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path in ("/security", "/security/", "/security/index.html") and (SECURITY_DIR / "index.html").exists():
            body = (SECURITY_DIR / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/security/scanner.js" and (SECURITY_DIR / "scanner.js").exists():
            body = (SECURITY_DIR / "scanner.js").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/state":
            self._json(state_payload())
        elif path == "/api/diff":
            q = parse_qs(urlparse(self.path).query)
            sid = q.get("sid", [""])[0]
            self._json(session_diff(sid))
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._authed():
            return self._json({"error": "unauthorized"}, 401)
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad json"}, 400)

        source = "local" if self.client_address[0] in ("127.0.0.1", "::1") else "remote"
        if path == "/api/act":
            return self._json(act(req, source))
        if path == "/api/merge":
            return self._json(merge_worktree(req.get("sid") or ""))
        if path == "/api/clear":
            for s in store.list_sessions():
                if s["state"] in ("done", "failed", "lost") and (not req.get("sid") or s["id"] == req["sid"]):
                    store.remove_session(s["id"])
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)


def act(req: dict, source: str) -> dict:
    sid = req.get("sid")
    sess = store.load_session(sid) if sid else None
    if not sess:
        return {"ok": False, "error": "会话不存在"}
    card = next((c for c in sess.get("cards", []) if c["id"] == req.get("card_id")), None)
    cmd: dict = {"source": source}
    decision = {"sid": sid, "agent": sess["name"], "source": source,
                "card_kind": card["kind"] if card else None,
                "risk": card["risk"] if card else None,
                "question": card["question"] if card else None,
                "context": card["context"] if card else None,
                "latency_sec": None}

    if "option" in req and card:
        opt = card["options"][int(req["option"])]
        cmd.update(keys=opt.get("keys", ""), label=opt["label"])
        if opt.get("ack"):
            cmd["ack_card"] = card["id"]
        decision.update(choice=opt["label"], recommended=opt.get("recommended", False),
                        options=[o["label"] for o in card["options"]])
    elif req.get("text"):
        cmd.update(text=req["text"], label=f"回复：{req['text'][:40]}")
        if card and card.get("sticky"):
            cmd["ack_card"] = card["id"]
        decision.update(choice="__text__", text=req["text"])
    elif req.get("action") == "interrupt":
        cmd.update(action="interrupt", label="中断（Ctrl-C）")
        decision.update(choice="__interrupt__")
    else:
        return {"ok": False, "error": "无效操作"}

    _push(sid, cmd)
    if card:
        decision["latency_sec"] = round(time.time() - card.get("created_at", time.time()), 1)
        store.log_decision(decision)  # Taste Compiler 的训练样本
    return {"ok": True}


def _push(sid: str, cmd: dict) -> None:
    text = cmd.pop("text", "")
    source = cmd.pop("source", "dash")
    rec_meta = dict(cmd)
    if text:
        rec_meta["text"] = text
    with open(store.home() / "inbox" / f"{sid}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), "source": source, **rec_meta}, ensure_ascii=False) + "\n")


def session_diff(sid: str) -> dict:
    sess = store.load_session(sid) if sid else None
    if not sess:
        return {"ok": False, "error": "会话不存在"}
    cwd = sess.get("cwd") or ""
    try:
        r = subprocess.run(["git", "diff", "HEAD"], capture_output=True, text=True, cwd=cwd, timeout=5)
        st = subprocess.run(["git", "status", "--short"], capture_output=True, text=True, cwd=cwd, timeout=3)
        return {"ok": True, "status": st.stdout.strip(), "diff": r.stdout[:30000]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def merge_worktree(sid: str) -> dict:
    """将已完成的 worktree 分支安全合并回主仓库。"""
    sess = store.load_session(sid) if sid else None
    if not sess:
        return {"ok": False, "error": "会话不存在"}
    repo = sess.get("worktree_repo")
    branch = sess.get("worktree_branch")
    wt_path = sess.get("cwd")
    if not repo or not branch:
        return {"ok": False, "error": "该会话未使用 --worktree / --sleep 隔离分支"}
    try:
        # 先将 worktree 中未提交改动自动暂存为一个提交，确保不丢改动
        st = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=wt_path, timeout=5)
        if st.stdout.strip():
            subprocess.run(["git", "add", "-A"], cwd=wt_path, check=True, timeout=5)
            subprocess.run(["git", "commit", "-m", f"aos({sess['name']}): 自动保存 worktree 交付"],
                           cwd=wt_path, check=True, capture_output=True, timeout=5)
        m = subprocess.run(["git", "merge", "--no-ff", branch, "-m", f"Merge {branch} via Attention OS"],
                           capture_output=True, text=True, cwd=repo, timeout=10)
        if m.returncode != 0:
            subprocess.run(["git", "merge", "--abort"], cwd=repo, capture_output=True, timeout=5)
            return {"ok": False, "error": f"存在合并冲突，已自动中止：{m.stderr.strip()[:200]}"}
        subprocess.run(["git", "worktree", "remove", "--force", wt_path], cwd=repo, capture_output=True, timeout=5)
        subprocess.run(["git", "branch", "-d", branch], cwd=repo, capture_output=True, timeout=5)
        sess["merged"] = True
        store.save_session(sess)
        return {"ok": True, "branch": branch}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def state_payload() -> dict:
    rb = Handler.relay_bridge
    relay_info = None
    if rb:
        mp = rb.mobile_params()
        relay_info = {
            "connected": rb.connected,
            "relay": mp["relay"],
            "room": mp["room"],
            "remote_url": f"{DEFAULT_REMOTE_SITE}/remote.html?relay={mp['relay']}&room={mp['room']}#{mp['key']}",
        }
    return {
        "sessions": store.list_sessions(),
        "brief": brief(),
        "taste": taste.profile(),
        "connect": {
            "lan_enabled": Handler.lan_enabled,
            "url": f"http://{lan_ip()}:{Handler.listen_port}/?t={Handler.token}",
            "relay": relay_info,
        },
        "now": time.time(),
    }


def serve(host: str = "127.0.0.1", port: int = 7788, relay_url: str | None = None) -> None:
    Handler.token = store.get_token()
    Handler.lan_enabled = (host == "0.0.0.0")
    Handler.listen_port = port
    Handler.relay_bridge = None
    if relay_url:
        rb = relay_mod.RelayBridge(relay_url, state_payload, lambda req: act(req, "remote"))
        rb.start()
        Handler.relay_bridge = rb
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"\n  ◉ Attention OS 驾驶舱已启动\n")
    print(f"    本机：  http://127.0.0.1:{port}/")
    if host == "0.0.0.0":
        print(f"    局域网：http://{lan_ip()}:{port}/?t={Handler.token}   （同一 Wi-Fi 下手机打开）")
    else:
        print("    提示：  加 --lan 允许局域网访问，加 --cloud 一键开启全球 E2EE 手机遥控")
    if Handler.relay_bridge:
        mp = Handler.relay_bridge.mobile_params()
        remote_url = f"{DEFAULT_REMOTE_SITE}/remote.html?relay={mp['relay']}&room={mp['room']}#{mp['key']}"
        print(f"    E2EE：  已启用全球零知识中继（房间 {mp['room']}）")
        print(f"    手机：  {remote_url}")
    print("\n    Ctrl-C 退出\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        if Handler.relay_bridge:
            Handler.relay_bridge.stop()
