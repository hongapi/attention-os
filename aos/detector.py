"""注意力内核 · 状态识别器。

输入：Agent 进程的原始 PTY 字节流。
输出：会话状态（running / waiting / idle）与粘性告警（danger / loop）。

设计原则：宁可漏报一次，也不要误报十次 —— 误报会摧毁用户对「打断」的信任。
"""

from __future__ import annotations

import codecs
import hashlib
import re
import time
from collections import deque
from dataclasses import dataclass, field

# ---------- ANSI 清洗 ----------

# 光标定位 / 擦除类序列 → 视为换行（TUI 用它们排版，不换行会把字段粘连在一起）
_CSI_BREAK = re.compile(r"\x1b\[[0-9;?]*[HfJ]|\x1b\[[0-9;?]*[ABEF]|\x1b\[2K")
_CSI_ANY = re.compile(r"\x1b\[[0-9;?<>=!]*[ -/]*[@-~]")
_OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_ESC_OTHER = re.compile(r"\x1b[()][A-Za-z0-9]|\x1b[=>78DEHMNOc]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def strip_ansi(s: str) -> str:
    s = _OSC.sub("", s)
    s = _CSI_BREAK.sub("\n", s)
    s = _CSI_ANY.sub("", s)
    s = _ESC_OTHER.sub("", s)
    return s


# ---------- 模式库 ----------

PROMPT_PATTERNS = [
    r"\(y/n\)", r"\[y/n\]", r"\[Y/n\]", r"\[y/N\]", r"\(yes/no\)",
    r"\bdo you want to\b", r"\bwould you like\b", r"\bare you sure\b",
    r"\ballow\b.*\?", r"\bproceed\??\s*$", r"\bcontinue\?", r"\bapprove\b",
    r"press enter", r"\bconfirm\b", r"waiting for (your )?(input|approval|confirmation)",
    r"是否", r"确认", r"允许", r"请选择", r"继续吗",
    r"[(\[][A-Za-z0-9]{1,8}(?:/[A-Za-z0-9]{1,8}){1,4}[)\]]\s*[:：]?\s*$",  # (A/B) [1/2/3] 式选择
]
_PROMPT_RE = re.compile("|".join(PROMPT_PATTERNS), re.IGNORECASE)

# 编号菜单：「❯ 1. Yes」「  2) No, and tell Claude...」
MENU_RE = re.compile(r"^\s*(?P<cursor>[❯>›▶→●])?\s*(?P<num>\d{1,2})[.)]\s+(?P<label>\S.{0,120})$")

DANGER_PATTERNS = {
    r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f|\brm\s+-[a-zA-Z]*f[a-zA-Z]*r": "递归强制删除文件",
    r"\bdrop\s+(table|database|schema)\b": "删除数据库对象",
    r"\btruncate\s+table\b": "清空数据表",
    r"\bdelete\s+from\s+\w+\s*;": "无条件删除表数据",
    r"\bgit\s+push\b.*(--force|\s-f\b)": "强制推送覆盖远端历史",
    r"\bgit\s+reset\s+--hard\b": "硬重置丢弃本地改动",
    r"\bgit\s+clean\s+-[a-zA-Z]*f": "清理未跟踪文件",
    r"\bchmod\s+-R\s+777\b": "全局开放权限",
    r"\bmkfs\b|\bdd\s+if=": "磁盘级写入",
    r"(curl|wget)\s+[^|]*\|\s*(sudo\s+)?(ba|z)?sh\b": "下载并直接执行远程脚本",
    r"\bterraform\s+destroy\b|\bkubectl\s+delete\b": "销毁基础设施资源",
    r"\bsudo\s+": "提权执行",
}
_DANGER = [(re.compile(p, re.IGNORECASE), why) for p, why in DANGER_PATTERNS.items()]

ERROR_RE = re.compile(r"(error|failed|failure|traceback|panic|exception|fatal)", re.IGNORECASE)

# 框线、装饰字符：清洗掉，避免污染决策卡
_DECOR = re.compile(r"[│┃┆┊╭╮╰╯─━┄┈═╔╗╚╝║┌┐└┘├┤┬┴┼▌▐█░▒▓]+")
_SPINNER = re.compile(r"^[\u2800-\u28ff✻✶✳✢✽·*◐◓◑◒|/\\-]+\s+")


def clean_line(s: str) -> str:
    s = re.sub(r"\s{2,}", " ", _DECOR.sub(" ", s)).strip()
    return _SPINNER.sub("", s)


def _norm(s: str) -> str:
    return re.sub(r"\d+", "#", s)


def danger_reason(text: str) -> str | None:
    for rx, why in _DANGER:
        if rx.search(text):
            return why
    return None


def _error_signature(line: str) -> str:
    s = line.lower()
    s = re.sub(r"0x[0-9a-f]+", "#", s)
    s = re.sub(r"\d+", "#", s)
    s = re.sub(r"(/[\w.\-]+)+", "/path", s)
    return hashlib.sha1(s.encode()).hexdigest()[:12]


# ---------- 识别器 ----------

@dataclass
class Detector:
    idle_prompt_sec: float = 1.5     # 输出静默多久后判断是否在等人
    idle_task_sec: float = 45.0      # 无提问但长时间静默 → 可能完成/在等下一条指令
    loop_threshold: int = 3          # 同一错误重复次数阈值
    tail_lines: int = 60

    lines: deque = field(default_factory=lambda: deque(maxlen=400))
    partial: str = ""
    last_output: float = field(default_factory=time.time)
    bytes_total: int = 0
    _decoder: object = field(default_factory=lambda: codecs.getincrementaldecoder("utf-8")("replace"))
    _err_counts: dict = field(default_factory=dict)
    _err_last_ts: dict = field(default_factory=dict)
    _alerted: set = field(default_factory=set)
    pending_alerts: list = field(default_factory=list)  # 新产生、待会话层消费的告警
    new_lines: list = field(default_factory=list)       # 新完成的行（供黑匣子日志）

    def feed(self, data: bytes) -> None:
        self.bytes_total += len(data)
        self.last_output = time.time()
        text = strip_ansi(self._decoder.decode(data))
        text = self.partial + text
        parts = re.split(r"\r?\n", text)
        self.partial = parts.pop()
        for raw in parts:
            raw = raw.rstrip("\r")  # PTY 的 ONLCR 会把 \n 变成 \r\n，叠加后出现 \r\r\n
            # 回车覆盖：只保留最后一次重绘的内容
            seg = raw.split("\r")[-1] if "\r" in raw else raw
            seg = _CTRL.sub("", seg)
            line = clean_line(seg)
            if not line:
                continue
            if self.lines and _norm(self.lines[-1]) == _norm(line):
                self.lines[-1] = line  # TUI 重绘（spinner / 计时器）只更新不追加
                continue
            self.lines.append(line)
            self.new_lines.append(line)
            self._scan_line(line)

    def _scan_line(self, line: str) -> None:
        now = time.time()
        why = danger_reason(line)
        if why:
            key = "danger:" + line[:160]
            if key not in self._alerted:
                self._alerted.add(key)
                self.pending_alerts.append({"kind": "danger", "reason": why, "line": line})
        if ERROR_RE.search(line):
            sig = _error_signature(line)
            # 2 秒内的重复视为同一次重绘，不计数
            if now - self._err_last_ts.get(sig, 0) >= 2.0:
                self._err_last_ts[sig] = now
                self._err_counts[sig] = self._err_counts.get(sig, 0) + 1
                n = self._err_counts[sig]
                if n >= self.loop_threshold and n % self.loop_threshold == 0:
                    self.pending_alerts.append({"kind": "loop", "reason": f"同一错误已重复 {n} 次", "line": line})

    def screen_tail(self) -> list[str]:
        tail = list(self.lines)[-self.tail_lines:]
        p = clean_line(_CTRL.sub("", self.partial.split("\r")[-1]))
        if p:
            tail.append(p)
        return tail

    def classify(self, now: float | None = None) -> str:
        """返回 running / waiting / idle。"""
        now = now or time.time()
        silent = now - self.last_output
        if self.bytes_total == 0:
            return "running"
        if silent < self.idle_prompt_sec:
            return "running"
        tail = self.screen_tail()[-15:]
        if any(_PROMPT_RE.search(l) for l in tail) or len(menu_options(tail)) >= 2:
            return "waiting"
        if tail and ("?" in tail[-1] or "？" in tail[-1] or tail[-1].rstrip().endswith((":", "："))) \
                and silent >= self.idle_prompt_sec * 2:
            return "waiting"
        if silent >= self.idle_task_sec:
            return "idle"
        return "running"


def menu_options(tail: list[str]) -> list[dict]:
    """只从紧贴屏幕底部的区域提取连续编号菜单（最多允许底部有 2 行提示/快捷键说明），
    避免把更早历史回合的旧菜单误抓给当前新问题。"""
    opts: list[dict] = []
    skipped = 0
    for line in reversed(tail):
        m = MENU_RE.match(line)
        if m:
            opts.append({"num": int(m.group("num")), "label": m.group("label").strip(),
                         "cursor": bool(m.group("cursor"))})
        elif opts:
            break
        else:
            skipped += 1
            if skipped > 2:
                return []
    opts.reverse()
    # 编号必须从 1 开始连续，避免把普通的有序列表误认为菜单
    if not opts or opts[0]["num"] != 1:
        return []
    for i, o in enumerate(opts):
        if o["num"] != i + 1:
            return []
    return opts
