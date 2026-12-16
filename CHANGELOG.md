# 更新日志

## v0.3.2 — 2026-12-17（安全体检合体开源版）
- **内置开源 AI 安全体检套件（`security/`）**：并入零依赖离线 5 项安全体检（Skill/MCP 投毒、端口公网暴露、密钥明文泄露、Auto-Run/YOLO 自动批准、数据库匿名读），形成「事前安全体检 + 事中熔断拍板 + 事后品味复盘」完整闭环。
- **CLI 与驾驶舱原生集成**：新增 `aos security [文件...]` 命令（浏览器离线体检或终端直扫配置文件）；驾驶舱与官网新增 `/security/` 入口。
- **官网开源免费化 + 真实 Waitlist 后端**：移除未接入支付的收费文案，主推 MIT 免费开源，并复用 Cloudflare Durable Object 接入 `/api/waitlist` 真实持久化预约。

## v0.3.0 — 2026-12-16（发版就绪版）
- **零知识 E2EE 双向隧道**：新增 [aos/crypto.py](aos/crypto.py)（Encrypt-then-MAC AEAD）与 [aos/relay.py](aos/relay.py)（零依赖 RFC 6455 WebSocket 客户端），支持 `aos dash --relay wss://...` 打通外网手机加密拍板。
- **零知识远程手机驾驶舱**：新增 `remote.html`（已同步至 `site/remote.html`），Web Crypto API 本地解密，密钥仅存于 URL `#fragment`，中继服务器永不可见明文。
- **多 Agent 适配器与预算熔断保险丝**：新增 [aos/adapters.py](aos/adapters.py)（内置 Claude Code / Codex / Gemini CLI / OpenCode & Aider 适配）与 `aos run --budget <USD>` 资金熔断机制，新增 `aos adapters` 命令。
- **开源分发就绪**：补全 `pyproject.toml`、`install.sh`、`packaging/homebrew/aos.rb` 与 MIT `LICENSE`。

## v0.2.0 — 2026-12-16
- **睡眠模式保险丝**：`aos run --sleep` 自动隔离 Git Worktree，高危/死循环自动熔断。
- **晨间简报 Diff & 一键 Merge**：支持在驾驶舱直接预览变更并将绿灯 Worktree 安全合回主分支。
- **Taste Compiler v0.1**：个人决策品味画像与历史匹配推荐，`aos taste` 命令。
- **PWA + Cloudflare Workers E2EE 中继**：补全 `manifest.json`、`sw.js` 与 `relay/` 服务端。
- **产品官网**：打造科幻工业美学静态站 `site/index.html`（含可点击 3 秒决策卡 Demo）。

## v0.1.0 — 2026-12-16
- 首个可运行 Attention Kernel 原型：通用 PTY 托管、状态识别、3 秒决策蒸馏、本地/局域网驾驶舱、单元测试与端到端闭环。
