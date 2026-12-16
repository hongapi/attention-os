# Attention OS — 路线图

## ✅ v0.1 内核原型（已完成）
- [x] 通用 PTY 托管（`aos run`），终端体验无损
- [x] 状态识别：running / waiting / idle / done / failed / lost
- [x] 决策蒸馏：方向键菜单、`(y/n)`、`(A/B)`、自由提问
- [x] 保险丝：高危命令告警、死循环告警
- [x] 本地 / 局域网 Web 驾驶舱（手机可用，令牌鉴权）
- [x] Taste 决策数据采集、黑匣子日志

## ✅ v0.2 夜间自治与品味雏形（已完成）
- [x] 睡眠模式：`--sleep` 自动 worktree 隔离 + 高危/死循环自动熔断
- [x] 晨间交付简报：worktree diff 预览 + 一键安全 Merge
- [x] Taste Compiler v0.1：个人决策品味画像与历史匹配推荐（`aos taste`）
- [x] PWA 离线壳（`manifest.json` + `sw.js`）+ Cloudflare Workers 零知识中继（`relay/`）
- [x] 产品官网 Landing Page（`site/index.html`）

## ✅ v0.3 发版就绪版（已完成）
- [x] 零依赖端到端加密（`aos/crypto.py`）+ RFC 6455 WebSocket 中继客户端（`aos/relay.py`）
- [x] 零知识远程手机驾驶舱（`remote.html`，Web Crypto API 字节级互通验证）
- [x] 多 Agent 适配器（Claude Code / Codex / Gemini CLI / OpenCode & Aider）+ `--budget` 预算熔断
- [x] 开源分发就绪：`pyproject.toml`、`install.sh`、Homebrew Formula、MIT License、Changelog

## 🚧 v0.4 商业发版与增长（下一步）
- [ ] 部署 `relay/` 到 Cloudflare Workers、部署 `site/` 到 Cloudflare Pages
- [ ] 推送开源仓库到 GitHub，发布 Release `v0.3.0` + 绑定 Stripe 创始会员支付链接
- [ ] 实拍 45 秒真实场景演示片，启动 Show HN / X / 即刻 同步发射
- [ ] Taste Compiler 自动代拍开关（经用户确认后对低风险 3x 一致模式自动放行）
- [ ] 语音拍板（手表 / 耳机 Web Speech / Whisper）

## 🌌 长期（1~10 年）
- Tauri 菜单栏原生驾驶舱 & Go 单二进制内核
- Team 团队版：高危变更路由到 CTO 手机审批 + 全链路审计黑匣子
- 从 AI Coding 扩到浏览器 Agent、运营 / 调研 / 财务 Agent 与具身智能
- **Attention Protocol**：所有硅基劳动力向人类请求授权、汇报进度、学习偏好的开放标准
