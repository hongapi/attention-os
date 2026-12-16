# Attention OS — 架构设计

## 1. 三层解耦（几十年不腐烂的结构）

```text
┌──────────────────────────────────────────────────────────┐
│ 3. Decision Surfaces 决策交互面（随硬件演进）               │
│    v0.1: 桌面/手机响应式 Web 驾驶舱                          │
│    未来: PWA 推送 / 手表 / 耳机语音 / AR 眼镜 / 车载          │
├──────────────────────────────────────────────────────────┤
│ 2. Attention Kernel 注意力内核（永久护城河）                 │
│    detector  状态识别   router  三级路由                     │
│    distiller 决策蒸馏   fuse    保险丝   taste  品味编译器    │
├──────────────────────────────────────────────────────────┤
│ 1. Worker Adapters 劳动力适配层（随 AI 演进热插拔）          │
│    v0.1: 任意 CLI Agent（PTY 通用适配）                      │
│    未来: 浏览器 Agent / 云端 Agent / 企业 RPA / 机器人        │
└──────────────────────────────────────────────────────────┘
```

## 2. v0.1 进程模型

```mermaid
flowchart LR
    U["用户终端"] <-->|"PTY 透传"| R["aos run（会话进程）"]
    R <-->|"PTY"| A["Agent 进程<br/>claude / codex / ..."]
    R -->|"写入状态"| S[("~/.aos/sessions/*.json")]
    D["aos dash（驾驶舱服务）"] -->|"读取"| S
    D -->|"写入指令"| I[("~/.aos/inbox/*.jsonl")]
    R -->|"轮询注入"| I
    P["手机 / 浏览器"] <-->|"HTTP 局域网 + Token"| D
    D -->|"记录选择"| T[("~/.aos/decisions.jsonl<br/>Taste 数据")]
```

**设计取舍：基于文件的 IPC，没有常驻守护进程。**
- 每个 `aos run` 独立工作，驾驶舱挂了 Agent 照跑；
- 状态即文件，天然可审计、可回放、易调试；
- v0.2 换成 Unix socket + 中继时，上层接口不变。

## 3. 状态机

```mermaid
stateDiagram-v2
    [*] --> running
    running --> waiting: 输出静默 且 屏幕尾部命中提问模式
    running --> danger: 命中高危操作模式
    running --> looping: 同一错误签名重复 ≥ 3 次
    waiting --> running: 收到输入 / 有新输出
    danger --> running: 用户批准或拒绝
    looping --> running: 用户介入
    running --> done: 退出码 0
    running --> failed: 退出码 ≠ 0
```

| 状态 | 注意力等级 | 行为 |
|------|-----------|------|
| running | 🟢 L0 静默 | 不打扰，只显示呼吸灯 |
| done / failed | 🟡 L1 简报 | 进入交付简报，等用户空闲时批阅 |
| waiting / danger / looping | 🔴 L2 决策卡 | 唯一允许打断用户的事件 |

## 4. 模块与源码对应

| 模块 | 文件 | 职责 |
|------|------|------|
| CLI 入口 | `aos/cli.py` | `run / dash / ls / send / brief` 子命令 |
| 会话托管 | `aos/session.py` | PTY 创建、终端透传、输出采样、指令注入 |
| 状态识别 | `aos/detector.py` | ANSI 清洗、提问/高危/死循环识别 |
| 决策蒸馏 | `aos/distiller.py` | 把屏幕尾部蒸馏为结构化决策卡（规则版，预留 LLM 接口） |
| 存储 | `aos/store.py` | 会话状态、收件箱、决策日志 |
| 驾驶舱 | `aos/dashboard.py` + `aos/web/index.html` | 本地 / 局域网 Web 驾驶舱 |

## 5. 迁移路线

| 阶段 | 内核 | 交互面 | 传输 |
|------|------|--------|------|
| v0.1（现在） | Python 标准库，零依赖 | 响应式 Web | 局域网 + Token |
| v0.2 | Go 单二进制（Homebrew 分发） | Tauri 菜单栏 + PWA 推送 | Cloudflare 中继 + E2EE |
| v0.3 | + LLM 蒸馏 + Taste Compiler | + 语音拍板 | + 团队审批 |
