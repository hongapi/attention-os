"""注意力内核 · 决策蒸馏器。

把一屏混乱的终端输出，蒸馏成一张「3 秒决策卡」：
  一句话背景 + 风险高亮 + 2~3 个一键选项。

v0.1 为规则版（零延迟、零成本、离线可用）。
设置环境变量 AOS_DISTILL_CMD 可接入任意 LLM 命令行做增强摘要：
  该命令从 stdin 读取 JSON {"agent","tail"}，向 stdout 输出一句中文摘要。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading

from .detector import _PROMPT_RE, danger_reason, menu_options

UP, DOWN, ENTER = "\x1b[A", "\x1b[B", "\r"

_YN_RE = re.compile(r"\(y/n\)|\[y/n\]|\[Y/n\]|\[y/N\]|\(yes/no\)", re.IGNORECASE)
_CHOICE_RE = re.compile(r"[(\[]([A-Za-z0-9]{1,8}(?:/[A-Za-z0-9]{1,8}){1,4})[)\]]")
_NOISE_RE = re.compile(r"^(esc to|\? for shortcuts|tab to|ctrl[+-]|shift[+-]|enter to)|\(esc to (interrupt|cancel)\)", re.IGNORECASE)


def _card_id(parts: list[str]) -> str:
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:10]


def _question_line(tail: list[str]) -> str:
    for line in reversed(tail):
        if _PROMPT_RE.search(line):
            return line
    for line in reversed(tail):
        if line.rstrip().endswith(("?", "？")):
            return line
    return tail[-1] if tail else ""


def _context(tail: list[str], question: str, n: int = 5) -> list[str]:
    """问题上方最有信息量的几行。"""
    try:
        idx = len(tail) - 1 - tail[::-1].index(question)
    except ValueError:
        idx = len(tail)
    ctx = [l for l in tail[max(0, idx - 12):idx]
           if len(l) > 2 and not _NOISE_RE.search(l) and not re.match(r"^\s*[❯>›]?\s*\d[.)]\s", l)]
    return ctx[-n:]


def build_waiting_card(agent: str, tail: list[str]) -> dict:
    tail15 = tail[-15:]
    opts = menu_options(tail15)
    question = _question_line(tail15)
    context = _context(tail15, question)
    # 仅在当前问题及其上下文里检测风险和 (y/n)，避免上一回合的旧日志串味
    scope = " ".join([*context, question])
    danger = danger_reason(scope)

    options: list[dict] = []
    if opts:
        cur = next((i for i, o in enumerate(opts) if o["cursor"]), None)
        for i, o in enumerate(opts):
            if cur is not None:
                delta = i - cur
                keys = (DOWN * delta if delta > 0 else UP * (-delta)) + ENTER
            else:
                keys = str(o["num"])
            options.append({"label": o["label"], "keys": keys})
        kind = "permission"
    elif _YN_RE.search(question):
        options = [{"label": "是（y）", "keys": "y" + ENTER}, {"label": "否（n）", "keys": "n" + ENTER}]
        kind = "permission"
    elif (m := _CHOICE_RE.search(question)):
        options = [{"label": v, "keys": v + ENTER} for v in m.group(1).split("/")]
        kind = "question"
    else:
        options = [{"label": "继续（回车）", "keys": ENTER}]
        kind = "question"

    risk = "high" if danger else ("medium" if kind == "permission" else "low")
    # 推荐项：高危时推荐最保守的选项（最后一个通常是「否」），否则推荐第一个
    for o in options:
        o["recommended"] = False
    if options:
        (options[-1] if risk == "high" and len(options) > 1 else options[0])["recommended"] = True

    title = {"permission": "需要你的许可", "question": "在等你回答"}[kind]
    return {
        "id": _card_id([question, *context, *[o["label"] for o in options]]),
        "kind": kind,
        "title": f"{agent} {title}",
        "question": question,
        "context": context,
        "risk": risk,
        "risk_reason": danger or "",
        "options": options,
        "allow_text": True,
    }


def build_idle_card(agent: str, tail: list[str]) -> dict:
    ctx = [l for l in tail[-8:] if not _NOISE_RE.search(l)][-4:]
    return {
        "id": _card_id(["idle", *ctx]),
        "kind": "idle",
        "title": f"{agent} 已安静很久",
        "question": "可能已完成当前任务，或在等你的下一条指令。",
        "context": ctx,
        "risk": "low",
        "risk_reason": "",
        "options": [],
        "allow_text": True,
    }


def build_alert_card(agent: str, alert: dict, tail: list[str]) -> dict:
    kind = alert["kind"]
    title = {"danger": f"{agent} 触发高危操作", "loop": f"{agent} 疑似陷入死循环"}[kind]
    return {
        "id": _card_id([kind, alert["line"]]),
        "kind": kind,
        "title": title,
        "question": alert["reason"],
        "context": [alert["line"]],
        "risk": "high" if kind == "danger" else "medium",
        "risk_reason": alert["reason"],
        "options": [
            {"label": "知道了，继续", "keys": "", "ack": True, "recommended": kind == "loop"},
            {"label": "立即中断（Ctrl-C）", "keys": "\x03", "ack": True, "recommended": kind == "danger"},
        ],
        "allow_text": True,
        "sticky": True,
    }


def enrich_async(card: dict, agent: str, tail: list[str], on_done) -> None:
    """可选：用外部 LLM 命令生成一句话摘要，完成后回调 on_done(card_id, summary)。"""
    cmd = os.environ.get("AOS_DISTILL_CMD")
    if not cmd:
        return

    def run():
        try:
            r = subprocess.run(cmd, shell=True, input=json.dumps({"agent": agent, "tail": tail[-40:]}, ensure_ascii=False),
                               capture_output=True, text=True, timeout=20)
            summary = r.stdout.strip().splitlines()[0][:200] if r.stdout.strip() else ""
            if summary:
                on_done(card["id"], summary)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()
