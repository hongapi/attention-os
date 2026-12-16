# Hongai Security

**免费的 AI 安全体检**：给个人和小团队用的网页工具，五项检查、约 10 秒出报告，告诉你装的 AI 工具安不安全。

在线用：https://hongai.space/security/ （部署中） · 直接打开本仓库的 `index.html` 也能用，断网也行。

## 它查什么

| # | 检查 | 查什么 |
|---|---|---|
| 01 | Skill / MCP 投毒 | SKILL.md、mcp.json 里藏的指令、偷读密钥目录、`curl \| bash`、零宽字符等投毒手法 |
| 02 | 端口公网暴露 | Ollama、n8n、Agent 网关是不是绑在 0.0.0.0 上、开了鉴权没有 |
| 03 | 密钥泄露 | .env、代码、配置里的明文 API Key（命中只显示头尾几位，其余打码） |
| 04 | 自动批准 | 编辑器 / Agent 设置里是不是开了 Auto-Run、YOLO、autoApprove |
| 05 | 数据库匿名读 | Supabase / Firebase 有没有开行级安全策略，可选填地址做一次匿名只读实测 |

每项 20 分，总分 100，报告逐项给证据和修复方法，可复制或下载为 Markdown。

## 隐私：本地运行，不上传

你粘贴的配置和密钥只在你自己的浏览器里分析，**不发往任何服务器，不保存**，关掉页面即消失。

唯一的例外是第 05 项的选填实测：只有你主动填了 Supabase 地址、表名和 anon key，浏览器才会直连你填的那个地址发一次只读请求。

## 文件说明

- `index.html` — 完整的体检页（单文件，零依赖，零外链字体，离线可用）
- `scanner.js` — 核心检测引擎 `HongaiScanner`，无 DOM 依赖的纯函数模块，可在浏览器和 Node 里复用：

```js
const { analyzeAll } = require('./scanner.js');
const results = analyzeAll({
  skillText: '...SKILL.md / mcp.json...',
  secretText: '....env...',
  autoText: '...settings.json...',
  dbText: '...数据库配置...',
  answers: { services: ['ollama'], binding: 'local', auth: 'yes', approve: 'ask', rls: 'on' },
  liveResult: null,
});
// results: 5 项 { score (0-20), status, findings, fixes }
```

## 开源策略：开源换信任，闭源保收入

这个仓库是 Hongai Security 的 **open-core** 开源部分（MIT 协议）：

- **开源**：五项检查的规则、扫描逻辑、报告格式（就是这个仓库的全部内容）
- **闭源**：云端规则更新、评分权重、Pro 功能、API 安全网关

一个要扫你密钥和配置的工具，代码不摊开给你看，你凭什么信它？这就是检测层开源的理由。欢迎审代码、提 Issue、交 PR。

## 路线

- **P0 · 进行中** — 网页体检（就是这一页），目标先拿 100 个真实用户
- **P1** — 桌面版体检：进 Hong 桌面客户端，自动盘点本机 Skill / MCP、监听端口和配置文件
- **P2** — API 安全网关：经 Hong API 的调用先过安检再放行
- **P3** — Pro 订阅：持续监控、规则云端更新、团队报告

## 背景

2026 年个人和小团队大多数 AI 安全事故，不输在攻击多高明，输在默认值没改：来路不明的 Skill 直接装、服务绑 0.0.0.0、密钥明文写文件、命令自动批准、数据库默认可读。先把这五个默认值改掉，比买更聪明的模型管用。

Hongai Security 是 [Hong API](https://hongai.space) 的 AI 时代安全套件（一个人在做，零客户起步，先获客再谈套件）。

## License

MIT — 见 [LICENSE](LICENSE)。
