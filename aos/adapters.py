"""Worker Adapters · 多 Agent 特征适配与费用/Token 实时解析。

让 Attention OS 无需修改任何官方 Agent 源码，就能精准理解：
  - Claude Code (`claude`)
  - OpenAI Codex CLI (`codex`)
  - Gemini CLI (`gemini`)
  - OpenCode / Aider (`opencode`, `aider`)
  - 任意自定义 CLI Agent (`generic`)

社区贡献新 Agent 适配只需往 BUILTIN_ADAPTERS 添加一条声明式配置。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Adapter:
    id: str
    display_name: str
    bin_names: tuple[str, ...]
    prompt_hints: tuple[str, ...] = ()
    noise_patterns: tuple[str, ...] = ()
    cost_patterns: tuple[str, ...] = ()
    token_patterns: tuple[str, ...] = ()


# 通用费用/Token 抓取（覆盖 Claude Code / Aider / Codex / OpenCode 常见状态栏输出）
_COMMON_COST_RE = [
    re.compile(r"(?:total\s+cost|cost|spent|session)\s*[:=]\s*\$(\d+(?:\.\d{1,4})?)", re.IGNORECASE),
    re.compile(r"\$(\d+\.\d{2,4})\s*(?:usd|spent|session|total)", re.IGNORECASE),
]
_COMMON_TOKEN_RE = [
    re.compile(r"(\d+(?:\.\d+)?)\s*([kKmM])\s*tokens?\b"),
    re.compile(r"tokens?\s*[:=]\s*(\d[\d,]{2,})", re.IGNORECASE),
]

BUILTIN_ADAPTERS: list[Adapter] = [
    Adapter(
        id="claude-code",
        display_name="Claude Code",
        bin_names=("claude", "claude-code"),
        prompt_hints=("Do you want to proceed?", "Allow once", "Allow for this session"),
        noise_patterns=(r"esc to interrupt", r"shift\+tab to cycle", r"\? for shortcuts"),
        cost_patterns=(r"Total cost:\s*\$(\d+(?:\.\d+)?)",),
    ),
    Adapter(
        id="codex",
        display_name="OpenAI Codex CLI",
        bin_names=("codex",),
        prompt_hints=("Approve", "Run command?", "Apply changes?"),
        noise_patterns=(r"ctrl\+c to interrupt", r"codex\s+v\d"),
    ),
    Adapter(
        id="gemini-cli",
        display_name="Gemini CLI",
        bin_names=("gemini", "gemini-cli"),
        prompt_hints=("Allow execution", "Yes, allow once", "Yes, allow always"),
        noise_patterns=(r"esc to cancel", r"ctrl\+t to"),
    ),
    Adapter(
        id="opencode",
        display_name="OpenCode / Aider",
        bin_names=("opencode", "aider"),
        prompt_hints=("Add .* to the chat", "Run shell command", "Apply edit"),
        cost_patterns=(r"Tokens:.*Cost:\s*\$(\d+(?:\.\d+)?)\s*session",),
    ),
]

GENERIC = Adapter(id="generic", display_name="Generic CLI Agent", bin_names=())


def match_adapter(argv: list[str]) -> Adapter:
    if not argv:
        return GENERIC
    binary = argv[0].rsplit("/", 1)[-1].lower()
    for a in BUILTIN_ADAPTERS:
        if binary in a.bin_names:
            return a
    return GENERIC


def parse_cost_usd(line: str, adapter: Adapter = GENERIC) -> float | None:
    """从 Agent 输出行中提取累计美元花费（若命中）。"""
    for pat in adapter.cost_patterns:
        m = re.search(pat, line, re.IGNORECASE)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    for rx in _COMMON_COST_RE:
        m = rx.search(line)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return None


def parse_tokens(line: str) -> int | None:
    """从输出行中提取 token 数量估算。"""
    m = _COMMON_TOKEN_RE[0].search(line)
    if m:
        val = float(m.group(1))
        unit = m.group(2).lower()
        return int(val * (1_000_000 if unit == "m" else 1_000))
    m = _COMMON_TOKEN_RE[1].search(line)
    if m:
        return int(m.group(1).replace(",", ""))
    return None
