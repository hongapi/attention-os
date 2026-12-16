# ◉ Attention OS

> **Don't babysit AI. Direct it.**  
> 别再盯着 AI 干活，指挥它。

[![License: MIT](https://img.shields.io/badge/License-MIT-3ddc97.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero-orange.svg)](#quick-start--30-秒上手)
[![E2EE](https://img.shields.io/badge/Remote-Zero--Knowledge%20E2EE-b89cff.svg)](#e2ee-remote--零知识外网遥控)

**Attention OS** is a local-first, zero-dependency **attention control kernel** for AI coding agents (**Claude Code**, **Codex CLI**, **Gemini CLI**, **OpenCode**, **Aider**, or any CLI agent).  
Run multiple agents in isolated Git worktrees, walk away from your desk, and only get tapped on your phone when a real human decision is needed.

**Attention OS** 是建在所有 CLI Agent 之上的**本地优先、零依赖「注意力控制内核」**。让多个 AI 在独立分支里静默干活，起身去喝咖啡，只在关键路口（高危操作 / 架构分歧 / 死循环 / 超预算）用手机拇指拍板。

- 🌐 **Live Landing & Interactive Demo**: https://attention-os-73a.pages.dev
- 📱 **Zero-Knowledge Remote Console**: https://attention-os-73a.pages.dev/remote.html
- 🛡️ **10-Second AI Security Checkup (Offline Web & CLI)**: https://attention-os-73a.pages.dev/security/

```text
Your Terminal ──► aos run --sleep -- claude ──► Agent runs natively (full PTY passthrough)
                        │
                        ├─ 🟢 L0 Silent   : coding, reading, testing (collapsed)
                        ├─ 🟡 L1 Brief    : finished / diff / one-click merge
                        └─ 🔴 L2 Decision : permission / high-risk / loop / budget fuse
                                    │
                  Desktop or Phone (E2EE) ◄── 1-tap decision, agent keeps running
```

---

## Why Attention OS?

Compute and AI intelligence are trending toward zero cost. Human working memory (4–7 items) and high-quality decision bandwidth (~4 hours/day) are biological constants. **Human attention is the true bottleneck.**

- **Zero-migration PTY adapter**: Works with any CLI agent without modifying it (`claude`, `codex`, `gemini`, `opencode`, `aider`, etc.).
- **3-level Attention Router**: Collapses noisy logs into L0/L1/L2 so only genuine decisions interrupt you.
- **3-second Decision Cards**: Distills messy terminal output into structured cards (arrow-key menus, `(y/n)`, `(A/B)`, free-text replies) with risk labels and optional LLM summaries (`AOS_DISTILL_CMD`).
- **Sleep Mode Fuses (`--sleep`)**: Auto-creates isolated `git worktree` branches; auto-trips on destructive commands (`rm -rf`, `DROP TABLE`, `git push --force`), error loops, or `--budget` caps.
- **Morning Brief & One-Click Merge**: Preview `git diff` right in the dashboard and merge green worktrees safely.
- **Zero-Knowledge E2EE Remote**: Built-in Cloudflare Workers + Durable Objects relay (`relay/`) with Encrypt-then-MAC AEAD (`aos/crypto.py`). The decryption key stays in the URL `#fragment` — the relay server only sees ciphertext.
- **Taste Compiler (`aos taste`)**: Records every choice locally (`~/.aos/decisions.jsonl`) to learn your risk tolerance and engineering preferences over time.
- **Built-in AI Security Checkup (`security/` & `aos security`)**: Pre-flight 5-point local security audit (Skill/MCP poisoning, exposed `0.0.0.0` ports, leaked plaintext API keys, YOLO/Auto-Run configs, anonymous DB read) — 100% offline in your browser or CLI, powered by the open-source `HongaiScanner` engine (`security/scanner.js`).

---

## Quick Start / 30 秒上手

Zero third-party dependencies — only **Python 3.9+** is required.

```bash
# 1. Clone & install locally (or add bin/ to PATH)
git clone https://github.com/hongapi/attention-os.git
cd attention-os
AOS_LOCAL=1 ./install.sh

# 2. Start the Mission Control dashboard
aos dash --lan            # Local + same-Wi-Fi mobile PWA
aos dash --cloud          # Global zero-knowledge E2EE mobile remote

# 3. Wrap any AI coding agent (your terminal experience stays 100% unchanged)
aos run --sleep --budget 5.0 -- claude
aos run --worktree --name refactor -- codex "Refactor order state machine"

# Try the built-in interactive demo right away (no API key needed)
aos run --name demo -- python3 examples/fake_agent.py
```

---

## CLI Commands / 常用命令

| Command | Description |
| :--- | :--- |
| `aos run [--name N] [--worktree] [--sleep] [--budget 5] -- <cmd>` | Wrap any CLI agent with PTY passthrough & fuses |
| `aos dash [--lan] [--cloud] [--relay wss://...] [--port 7788]` | Start desktop/mobile dashboard (local PWA or global E2EE) |
| `aos ls` | List active sessions and pending decision cards |
| `aos send <session_id> <text>` | Send a reply to a running session from CLI |
| `aos brief` | Print delivery summary, blocked time, and remote decision stats |
| `aos taste` | View your Taste Compiler decision profile |
| `aos adapters` | List built-in Worker Adapters |
| `aos security [files...]` | Open offline AI Security Checkup in browser, or scan config files in terminal |
| `aos clean` | Remove finished sessions |

---

## E2EE Remote / 零知识外网遥控

1. Self-host your own zero-knowledge relay on Cloudflare's free tier in 30 seconds:
   ```bash
   cd relay && npx wrangler login && npx wrangler deploy
   ```
2. Connect your local dashboard:
   ```bash
   aos dash --relay wss://<your-worker>.workers.dev
   ```
3. Open the printed `remote.html?relay=...#<key>` link on your phone. Your code and logs never leave your machine; the key in `#<key>` is never sent to any server.

---

## Optional: LLM Decision Summaries / 可选 LLM 摘要

```bash
export AOS_DISTILL_CMD='your-llm-cli --prompt "Summarize what decision this agent is waiting for in one sentence"'
```

---

## Development & Tests / 测试

```bash
python3 -m unittest discover tests -v   # 18 unit & Python↔WebCrypto E2EE interop tests
python3 tests/e2e_demo.py               # Full PTY + simulated remote decision E2EE loop
```

---

## Docs / 文档

- [Product Requirements (PRD)](docs/PRD.md)
- [Architecture](docs/ARCHITECTURE.md)
- [AI Security Scanner (`security/`)](security/README.md)
- [Roadmap](docs/ROADMAP.md)
- [Changelog](CHANGELOG.md)

---

## Recommended Multi-Model Gateway / 推荐搭配

Attention OS works with any model provider or API gateway.  
If you want **one account and one API Key** across **42+ flagship models** (Claude, GPT, DeepSeek, Gemini) for your coding agents — plus native AI 3D modeling inside SketchUp / Rhino / Blender / 3ds Max — check out **[HongAI (hongai.space)](https://hongai.space)** (100K free tokens on sign-up, pay-as-you-go with non-expiring balance).

Attention OS 兼容任意模型通道。如果你希望用一个账号和 API Key 统一调度 Claude、GPT、DeepSeek、Gemini 等 42+ 主流模型（新用户注册即送 10 万 Tokens、按量计费不过期），或体验桌面端 Rhino / SketchUp 原生 AI 建模，欢迎了解 **[HongAI · hongai.space](https://hongai.space)**。

---

## License

MIT License — see [LICENSE](LICENSE).
