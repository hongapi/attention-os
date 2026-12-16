"""Worker Adapter · 通用 PTY 会话托管。

`aos run -- <cmd>` 把任意 CLI Agent 放进伪终端：
  - 用户终端体验完全不变（原样透传输入输出、窗口大小）；
  - 输出同步喂给状态识别器；
  - 远程指令（驾驶舱 / 手机）从收件箱注入到 Agent 的 stdin。
"""

from __future__ import annotations

import errno
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import termios
import time
import tty
import uuid
from pathlib import Path

from . import adapters, store, taste
from .detector import Detector
from .distiller import build_alert_card, build_idle_card, build_waiting_card, enrich_async


def _winsize(fd: int) -> bytes | None:
    try:
        return fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8)
    except OSError:
        return None


def make_worktree(name: str) -> tuple[str, str, str]:
    """为会话创建独立 git worktree，返回 (worktree_path, repo_root, branch_name)。"""
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if root.returncode != 0:
        raise SystemExit("aos: --worktree 需要在 git 仓库中运行")
    top = Path(root.stdout.strip())
    path = top / ".aos-worktrees" / name
    branch = f"aos/{name}"
    r = subprocess.run(["git", "worktree", "add", "-b", branch, str(path)], capture_output=True, text=True, cwd=top)
    if r.returncode != 0:
        raise SystemExit(f"aos: 创建 worktree 失败：{r.stderr.strip()}")
    return str(path), str(top), branch


def git_diff_stat(cwd: str) -> dict:
    """获取目录的 git 变更摘要（文件数、增删行数、分支名）。"""
    try:
        br = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, cwd=cwd, timeout=2)
        if br.returncode != 0:
            return {}
        branch = br.stdout.strip()
        st = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=cwd, timeout=2)
        dirty_files = [l for l in st.stdout.splitlines() if l.strip()]
        num = subprocess.run(["git", "diff", "--numstat", "HEAD"], capture_output=True, text=True, cwd=cwd, timeout=2)
        added = deleted = 0
        for line in num.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                added += int(parts[0])
                deleted += int(parts[1])
        return {"branch": branch, "files": len(dirty_files), "added": added, "deleted": deleted}
    except Exception:
        return {}


class Session:
    def __init__(self, argv: list[str], name: str | None = None, cwd: str | None = None,
                 sleep_mode: bool = False, max_loops: int = 0, budget_usd: float = 0.0,
                 worktree_repo: str | None = None, worktree_branch: str | None = None):
        self.argv = argv
        self.id = uuid.uuid4().hex[:8]
        self.adapter = adapters.match_adapter(argv)
        self.name = name or Path(argv[0]).name
        self.cwd = cwd or os.getcwd()
        self.sleep_mode = sleep_mode
        self.max_loops = max_loops or (3 if sleep_mode else 0)
        self.budget_usd = budget_usd or (5.0 if sleep_mode else 0.0)
        self.cost_usd = 0.0
        self.tokens = 0
        self.worktree_repo = worktree_repo
        self.worktree_branch = worktree_branch
        self.fuse_tripped: str | None = None
        self.det = Detector()
        self.alerts: list[dict] = []      # 粘性告警卡（危险 / 死循环），需用户确认
        self.card: dict | None = None     # 当前实时决策卡（等待输入 / 空闲）
        self.summaries: dict[str, str] = {}
        self.events: list[dict] = []      # 关键事件时间线（黑匣子雏形）
        self.state = "running"
        self.exit_code: int | None = None
        self.started_at = time.time()
        self.waited_sec = 0.0             # 累计被阻塞等待人类的时长
        self._wait_since: float | None = None
        self._dirty = True
        self._last_save = 0.0
        self._last_git_ts = 0.0
        self._git_stat: dict = {}
        log_dir = store.home() / "logs"
        log_dir.mkdir(exist_ok=True)
        self.log = open(log_dir / f"{self.id}.log", "a", encoding="utf-8")

    # ---------- 状态 ----------

    def _event(self, kind: str, text: str) -> None:
        self.events.append({"ts": time.time(), "kind": kind, "text": text})
        self.events = self.events[-50:]
        self._dirty = True

    def level(self) -> int:
        if self.alerts or self.state == "waiting":
            return 2
        if self.state in ("done", "failed", "idle"):
            return 1
        return 0

    def snapshot(self) -> dict:
        cards = list(self.alerts) + ([self.card] if self.card else [])
        for c in cards:
            if c["id"] in self.summaries:
                c["summary"] = self.summaries[c["id"]]
        waited = self.waited_sec + (time.time() - self._wait_since if self._wait_since else 0)
        now = time.time()
        if now - self._last_git_ts > 5.0 or self.exit_code is not None:
            self._git_stat = git_diff_stat(self.cwd)
            self._last_git_ts = now
        return {
            "id": self.id, "name": self.name, "argv": self.argv, "cwd": self.cwd,
            "pid": self.pid, "state": self.state, "level": self.level(),
            "exit_code": self.exit_code, "started_at": self.started_at,
            "last_output": self.det.last_output, "bytes": self.det.bytes_total,
            "waited_sec": round(waited, 1), "cards": cards,
            "tail": self.det.screen_tail()[-12:], "events": self.events[-20:],
            "sleep_mode": self.sleep_mode, "fuse_tripped": self.fuse_tripped,
            "adapter": self.adapter.id, "cost_usd": round(self.cost_usd, 4),
            "budget_usd": self.budget_usd, "tokens": self.tokens,
            "worktree_repo": self.worktree_repo, "worktree_branch": self.worktree_branch,
            "git": self._git_stat,
        }

    def save(self, force: bool = False) -> None:
        now = time.time()
        if force or self._dirty or now - self._last_save > 1.0:
            store.save_session(self.snapshot())
            self._dirty = False
            self._last_save = now

    def _on_summary(self, card_id: str, summary: str) -> None:
        self.summaries[card_id] = summary
        self._dirty = True

    def tick(self) -> None:
        # 1) 消费识别器产生的新行与告警，同时抓取费用/Token 并检测预算保险丝
        for line in self.det.new_lines:
            self.log.write(line + "\n")
            c = adapters.parse_cost_usd(line, self.adapter)
            if c is not None and c > self.cost_usd:
                self.cost_usd = c
                if self.budget_usd > 0 and self.cost_usd >= self.budget_usd and not self.fuse_tripped:
                    self.fuse_tripped = f"预算保险丝已熔断（已花费 ${self.cost_usd:.2f} / 上限 ${self.budget_usd:.2f}）"
                    self._write_child(b"\x03")
                    self._event("fuse", self.fuse_tripped)
                    card = build_alert_card(self.name, {"kind": "danger", "reason": self.fuse_tripped, "line": line}, self.det.screen_tail())
                    card["created_at"] = time.time()
                    self.alerts.append(card)
            tok = adapters.parse_tokens(line)
            if tok is not None and tok > self.tokens:
                self.tokens = tok
        if self.det.new_lines:
            self.log.flush()
            self.det.new_lines.clear()
            self._dirty = True
        for a in self.det.pending_alerts:
            card = taste.annotate_card(build_alert_card(self.name, a, self.det.screen_tail()))
            card["created_at"] = time.time()
            if all(c["id"] != card["id"] for c in self.alerts):
                self.alerts.append(card)
                self._event(a["kind"], a["reason"] + "：" + a["line"][:120])
                enrich_async(card, self.name, self.det.screen_tail(), self._on_summary)
                # 睡眠模式保险丝：高危操作或达到死循环上限时自动发送 Ctrl-C 挂起，防通宵失控
                if self.sleep_mode and not self.fuse_tripped:
                    if a["kind"] == "danger":
                        self.fuse_tripped = f"睡眠保险丝已熔断（高危操作：{a['reason']}）"
                        self._write_child(b"\x03")
                        self._event("fuse", self.fuse_tripped)
                    elif a["kind"] == "loop" and self.max_loops:
                        self.fuse_tripped = f"睡眠保险丝已熔断（{a['reason']}）"
                        self._write_child(b"\x03")
                        self._event("fuse", self.fuse_tripped)
        self.det.pending_alerts.clear()

        # 2) 状态分类
        if self.exit_code is not None:
            return
        st = self.det.classify()
        if st == "waiting":
            card = taste.annotate_card(build_waiting_card(self.name, self.det.screen_tail()))
            if not self.card or self.card["id"] != card["id"]:
                card["created_at"] = time.time()
                self.card = card
                self._event("waiting", card["question"][:160])
                enrich_async(card, self.name, self.det.screen_tail(), self._on_summary)
            if self._wait_since is None:
                self._wait_since = time.time()
        elif st == "idle":
            if not self.card or self.card["kind"] != "idle":
                self.card = build_idle_card(self.name, self.det.screen_tail())
                self.card["created_at"] = time.time()
                self._event("idle", "长时间无输出")
        else:
            self.card = None
            if self._wait_since is not None:
                self.waited_sec += time.time() - self._wait_since
                self._wait_since = None
        if st != self.state:
            self.state = st
            self._dirty = True

    # ---------- 指令 ----------

    def apply(self, cmd: dict) -> None:
        if cmd.get("ack_card"):
            self.alerts = [c for c in self.alerts if c["id"] != cmd["ack_card"]]
        keys = cmd.get("keys") or ""
        if cmd.get("action") == "interrupt":
            keys = "\x03"
        if cmd.get("text"):
            keys = cmd["text"] + ("\r" if cmd.get("enter", True) else "")
        if keys:
            self._write_child(keys.encode())
            # 注入后立即让当前卡失效，等待新的屏幕状态
            self.card = None
            self.det.last_output = time.time()
        self._event("command", f"[{cmd.get('source', '?')}] {cmd.get('label') or repr(keys)[:60]}")

    def _write_child(self, data: bytes) -> None:
        try:
            os.write(self.master, data)
        except OSError:
            pass

    # ---------- 主循环 ----------

    def run(self) -> int:
        stdin_fd = sys.stdin.fileno()
        stdout_fd = sys.stdout.fileno()
        is_tty = os.isatty(stdin_fd)
        ws = _winsize(stdin_fd) if is_tty else None

        pid, master = pty.fork()
        if pid == 0:  # 子进程
            if ws:
                fcntl.ioctl(sys.stdout.fileno(), termios.TIOCSWINSZ, ws)
            os.chdir(self.cwd)
            os.environ["AOS_SESSION"] = self.id
            try:
                os.execvp(self.argv[0], self.argv)
            except FileNotFoundError:
                os.write(2, f"aos: 找不到命令 {self.argv[0]}\n".encode())
                os._exit(127)

        self.pid, self.master = pid, master
        inbox = store.InboxReader(self.id)
        self._event("start", " ".join(self.argv))
        self.save(force=True)

        old_attr = None
        if is_tty:
            old_attr = termios.tcgetattr(stdin_fd)
            tty.setraw(stdin_fd)

            def on_winch(*_):
                w = _winsize(stdin_fd)
                if w:
                    fcntl.ioctl(master, termios.TIOCSWINSZ, w)
                    os.kill(pid, signal.SIGWINCH)
            signal.signal(signal.SIGWINCH, on_winch)

        read_fds = [master] + ([stdin_fd] if is_tty else [])
        try:
            while True:
                try:
                    r, _, _ = select.select(read_fds, [], [], 0.25)
                except InterruptedError:
                    continue
                if master in r:
                    try:
                        data = os.read(master, 65536)
                    except OSError as e:
                        if e.errno == errno.EIO:
                            break  # 子进程已关闭 PTY
                        raise
                    if not data:
                        break
                    os.write(stdout_fd, data)
                    self.det.feed(data)
                if stdin_fd in r:
                    data = os.read(stdin_fd, 4096)
                    if data:
                        self._write_child(data)
                        self.card = None
                    else:
                        read_fds.remove(stdin_fd)
                for cmd in inbox.poll():
                    self.apply(cmd)
                self.tick()
                self.save()
        finally:
            if old_attr is not None:
                termios.tcsetattr(stdin_fd, termios.TCSAFLUSH, old_attr)

        _, status = os.waitpid(pid, 0)
        self.exit_code = os.waitstatus_to_exitcode(status)
        self.state = "done" if self.exit_code == 0 else "failed"
        self.card = None
        if self._wait_since:
            self.waited_sec += time.time() - self._wait_since
            self._wait_since = None
        self.tick()
        self._event("exit", f"退出码 {self.exit_code}")
        self.save(force=True)
        self.log.close()
        return self.exit_code
