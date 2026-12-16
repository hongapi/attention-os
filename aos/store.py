"""基于文件的存储层：会话状态、指令收件箱、决策日志（Taste 数据）。

目录结构（默认 ~/.aos，可用 AOS_HOME 覆盖）：
  sessions/<id>.json     会话最新状态快照（原子写入）
  inbox/<id>.jsonl       发往会话的指令（追加写入，会话按偏移量消费）
  decisions.jsonl        所有人类决策记录 —— Taste Compiler 的训练数据
  token                  驾驶舱局域网访问令牌
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any


def home() -> Path:
    p = Path(os.environ.get("AOS_HOME", Path.home() / ".aos"))
    (p / "sessions").mkdir(parents=True, exist_ok=True)
    (p / "inbox").mkdir(parents=True, exist_ok=True)
    return p


def _atomic_write(path: Path, data: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


# ---------- sessions ----------

def save_session(state: dict[str, Any]) -> None:
    state["updated_at"] = time.time()
    _atomic_write(home() / "sessions" / f"{state['id']}.json",
                  json.dumps(state, ensure_ascii=False))


def load_session(sid: str) -> dict[str, Any] | None:
    p = home() / "sessions" / f"{sid}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def list_sessions() -> list[dict[str, Any]]:
    out = []
    for p in (home() / "sessions").glob("*.json"):
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        # 进程已消失但状态仍是活跃态 → 标记为 lost
        if s.get("state") not in ("done", "failed", "lost") and not _pid_alive(s.get("pid")):
            s["state"] = "lost"
            s["level"] = 1
        out.append(s)
    out.sort(key=lambda s: (-s.get("level", 0), -s.get("started_at", 0)))
    return out


def remove_session(sid: str) -> None:
    for p in (home() / "sessions" / f"{sid}.json", home() / "inbox" / f"{sid}.jsonl"):
        p.unlink(missing_ok=True)


def _pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


# ---------- inbox ----------

def push_command(sid: str, text: str, source: str = "cli", meta: dict | None = None) -> None:
    rec = {"ts": time.time(), "text": text, "source": source, **(meta or {})}
    with open(home() / "inbox" / f"{sid}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class InboxReader:
    """会话进程按字节偏移量增量读取自己的收件箱。"""

    def __init__(self, sid: str):
        self.path = home() / "inbox" / f"{sid}.jsonl"
        self.path.touch()
        self.offset = self.path.stat().st_size  # 只消费启动之后的指令

    def poll(self) -> list[dict[str, Any]]:
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            return []
        if size <= self.offset:
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            f.seek(self.offset)
            chunk = f.read()
            self.offset = f.tell()
        out = []
        for line in chunk.splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out


# ---------- decisions (Taste Compiler 数据) ----------

def log_decision(rec: dict[str, Any]) -> None:
    rec = {"ts": time.time(), **rec}
    with open(home() / "decisions.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read_decisions(limit: int = 200) -> list[dict[str, Any]]:
    p = home() / "decisions.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()[-limit:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


# ---------- token ----------

def get_token() -> str:
    p = home() / "token"
    if p.exists():
        return p.read_text().strip()
    tok = secrets.token_urlsafe(18)
    p.write_text(tok)
    os.chmod(p, 0o600)
    return tok
