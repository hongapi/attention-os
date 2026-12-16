"""Attention Kernel · Taste Compiler（品味编译器 v0.1）。

每一次你在决策卡上点击「选 A 不选 B」，都是珍贵的个人工程品味样本。
Taste Compiler 从 ~/.aos/decisions.jsonl 中持续提炼你的决策画像：
  1. 风险偏好（高危操作时的保守度）
  2. 同类问题的一致选择模式
  3. 决策响应速度与远程拍板习惯
  4. 为新决策卡注入「基于你历史品味的建议」
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from . import store

_CONSERVATIVE_RE = re.compile(r"(no\b|否|中断|拒绝|跳过|cancel|abort|deny|__interrupt__)", re.IGNORECASE)


def _question_sig(text: str) -> str:
    s = (text or "").lower().strip()
    s = re.sub(r"\d+", "#", s)
    s = re.sub(r"\s+", " ", s)
    return s[:80]


def profile(decisions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    rows = store.read_decisions(2000) if decisions is None else decisions
    total = len(rows)
    if not total:
        return {
            "total": 0,
            "remote_count": 0,
            "remote_ratio": 0.0,
            "avg_latency_sec": 0.0,
            "high_risk_total": 0,
            "high_risk_conservative_ratio": 0.0,
            "top_patterns": [],
            "style_label": "样本积累中（再拍板几次即可编译你的品味画像）",
        }

    remote = sum(1 for r in rows if r.get("source") == "remote")
    latencies = [float(r["latency_sec"]) for r in rows if isinstance(r.get("latency_sec"), (int, float)) and 0 <= r["latency_sec"] < 3600]
    avg_lat = round(sum(latencies) / len(latencies), 1) if latencies else 0.0

    high_rows = [r for r in rows if r.get("risk") == "high"]
    high_cons = sum(1 for r in high_rows if _CONSERVATIVE_RE.search(str(r.get("choice") or "")))
    cons_ratio = round(high_cons / len(high_rows), 2) if high_rows else 0.0

    # 统计 (question_sig, choice) 出现频次
    pat_counts: Counter = Counter()
    for r in rows:
        q = _question_sig(r.get("question") or "")
        ch = str(r.get("choice") or "")
        if q and ch and ch != "__text__":
            pat_counts[(q, ch)] += 1

    top_patterns = [
        {"question": q, "choice": ch, "count": n, "auto_ready": n >= 3}
        for (q, ch), n in pat_counts.most_common(5)
    ]

    if len(high_rows) >= 2 and cons_ratio >= 0.7:
        style = "审慎架构师（对高危操作零容忍）"
    elif len(high_rows) >= 2 and cons_ratio <= 0.3:
        style = "激进推进派（高自主放行）"
    elif total >= 5:
        style = "均衡指挥官（按场景权衡取舍）"
    else:
        style = f"编译中（已采集 {total} 条样本）"

    return {
        "total": total,
        "remote_count": remote,
        "remote_ratio": round(remote / total, 2),
        "avg_latency_sec": avg_lat,
        "high_risk_total": len(high_rows),
        "high_risk_conservative_ratio": cons_ratio,
        "top_patterns": top_patterns,
        "style_label": style,
    }


def annotate_card(card: dict[str, Any], decisions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """根据用户历史品味，为新决策卡附上品味提示并校准推荐项。"""
    rows = store.read_decisions(500) if decisions is None else decisions
    if not rows or not card.get("options"):
        return card

    q_sig = _question_sig(card.get("question") or "")
    same_q = [r for r in rows if _question_sig(r.get("question") or "") == q_sig and r.get("choice") not in (None, "__text__")]

    if len(same_q) >= 2:
        top_choice, cnt = Counter(str(r["choice"]) for r in same_q).most_common(1)[0]
        if cnt >= 2:
            for o in card["options"]:
                if o["label"] == top_choice:
                    for x in card["options"]:
                        x["recommended"] = False
                    o["recommended"] = True
                    card["taste_note"] = f"Taste 匹配：过去 {len(same_q)} 次同类问题，你有 {cnt} 次选择了「{top_choice}」"
                    card["auto_eligible"] = (cnt >= 3 and card.get("risk") != "high")
                    return card

    # 次级匹配：按高危风险偏好给出提示
    if card.get("risk") == "high":
        high_rows = [r for r in rows if r.get("risk") == "high"]
        if len(high_rows) >= 2:
            cons = sum(1 for r in high_rows if _CONSERVATIVE_RE.search(str(r.get("choice") or "")))
            if cons / len(high_rows) >= 0.7:
                card["taste_note"] = f"Taste 提醒：你过去 {len(high_rows)} 次高危操作中有 {cons} 次选择拦截/拒绝"
    return card
