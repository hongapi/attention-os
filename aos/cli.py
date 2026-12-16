"""aos 命令行入口。

  aos run [--name N] [--worktree] -- <agent 命令...>   托管一个 Agent
  aos dash [--lan] [--port 7788]                       启动驾驶舱
  aos ls                                               列出会话
  aos send <会话ID> <文本>                              向会话发送一行输入
  aos brief                                            交付简报
  aos clean                                            清理已结束的会话
"""

from __future__ import annotations

import argparse
import sys
import time

from . import __version__, store

ICON = {"running": "🟢", "waiting": "🔴", "idle": "🟡", "done": "✅", "failed": "❌", "lost": "⚪"}
STATE_ZH = {"running": "运行中", "waiting": "等你拍板", "idle": "已安静", "done": "完成", "failed": "失败", "lost": "已失联"}


def _dur(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m{sec % 60:02d}s"
    return f"{sec // 3600}h{sec % 3600 // 60:02d}m"


def cmd_run(a) -> int:
    argv = a.argv[1:] if a.argv and a.argv[0] == "--" else a.argv
    if not argv:
        print("用法：aos run [--name N] [--worktree] [--sleep] -- <命令...>", file=sys.stderr)
        return 2
    from .session import Session, make_worktree
    name = a.name or argv[0].rsplit("/", 1)[-1]
    use_wt = a.worktree or a.sleep
    cwd = repo = branch = None
    if use_wt:
        cwd, repo, branch = make_worktree(f"{name}-{int(time.time()) % 100000}")
    s = Session(argv, name=name, cwd=cwd, sleep_mode=a.sleep, max_loops=a.max_loops,
                budget_usd=a.budget, worktree_repo=repo, worktree_branch=branch)
    mode = f" · 🌙 睡眠保险丝（预算 ${s.budget_usd:.2f}）" if a.sleep else (f" · 💰 预算上限 ${a.budget:.2f}" if a.budget else "")
    print(f"\x1b[2m◉ aos 会话 {s.id} · {name}{mode} · 驾驶舱 http://127.0.0.1:7788/\x1b[0m", file=sys.stderr)
    code = s.run()
    print(f"\x1b[2m◉ aos 会话 {s.id} 结束 · 退出码 {code} · 等待人类 {_dur(s.waited_sec)}\x1b[0m", file=sys.stderr)
    return code


def cmd_ls(a) -> int:
    ss = store.list_sessions()
    if not ss:
        print("暂无会话。用 `aos run -- <命令>` 启动一个。")
        return 0
    now = time.time()
    for s in ss:
        cards = len(s.get("cards", []))
        print(f"{ICON.get(s['state'], '?')} {s['id']}  {s['name']:<12} {STATE_ZH.get(s['state'], s['state']):<6}"
              f"  运行 {_dur(now - s['started_at']):>7}  决策卡 {cards}  {s['cwd']}")
        for c in s.get("cards", []):
            print(f"     └─ [{c['risk']}] {c['title']}：{c['question'][:80]}")
    return 0


def cmd_send(a) -> int:
    if not store.load_session(a.sid):
        print(f"会话 {a.sid} 不存在", file=sys.stderr)
        return 1
    store.push_command(a.sid, " ".join(a.text), source="cli")
    return 0


def cmd_brief(a) -> int:
    from .dashboard import brief
    b = brief()
    print("\n  ◉ Attention OS · 交付简报\n")
    print(f"    会话总数   {b['sessions']}      运行中 {b['running']}   等你拍板 {b['need_you']}")
    print(f"    已完成     {b['done']}      失败/失联 {b['failed']}")
    print(f"    累计阻塞   {_dur(b['waited_sec'])}（Agent 等待人类的总时长，越低越好）")
    print(f"    24h 决策   {b['decisions_24h']} 次，其中远程拍板 {b['remote_decisions_24h']} 次\n")
    for s in store.list_sessions():
        print(f"    {ICON.get(s['state'], '?')} {s['name']:<12} {STATE_ZH.get(s['state'], s['state'])}"
              + (f"（退出码 {s['exit_code']}）" if s.get("exit_code") not in (None, 0) else ""))
    print()
    return 0


def cmd_clean(a) -> int:
    n = 0
    for s in store.list_sessions():
        if s["state"] in ("done", "failed", "lost"):
            store.remove_session(s["id"])
            n += 1
    print(f"已清理 {n} 个结束的会话")
    return 0


def cmd_taste(a) -> int:
    from . import taste
    p = taste.profile()
    print("\n  ◉ Attention OS · Taste Compiler（个人品味画像）\n")
    print(f"    风格判定   {p['style_label']}")
    print(f"    累计决策   {p['total']} 次（远程拍板 {p['remote_count']} 次 / {int(p['remote_ratio']*100)}%）")
    print(f"    平均耗时   {p['avg_latency_sec']}s / 次决策")
    if p["high_risk_total"]:
        print(f"    高危保守率 {int(p['high_risk_conservative_ratio']*100)}%（{p['high_risk_total']} 次高危操作）")
    if p["top_patterns"]:
        print("\n    高频一致模式：")
        for item in p["top_patterns"]:
            tag = " [可自动代拍]" if item["auto_ready"] else ""
            print(f"      · ({item['count']}x) {item['question'][:46]} → {item['choice']}{tag}")
    print()
    return 0


def cmd_adapters(a) -> int:
    from .adapters import BUILTIN_ADAPTERS
    print("\n  ◉ Attention OS · 已内置 Worker Adapters\n")
    for ad in BUILTIN_ADAPTERS:
        print(f"    · {ad.display_name:<20} 命令: {', '.join(ad.bin_names)}")
    print("    · Generic CLI Agent    命令: <任意终端 Agent，通用 PTY 自动适配>\n")
    return 0


def cmd_security(a) -> int:
    import json
    import shutil
    import subprocess
    import webbrowser
    from pathlib import Path

    sec_dir = Path(__file__).resolve().parent.parent / "security"
    html_file = sec_dir / "index.html"
    scanner_js = sec_dir / "scanner.js"
    if not a.files:
        if not html_file.exists():
            print("找不到本地安全体检页面 security/index.html", file=sys.stderr)
            return 1
        url = html_file.as_uri()
        print(f"\n  🛡️  正在打开本地离线 AI 安全体检：{url}\n")
        webbrowser.open(url)
        return 0

    if not shutil.which("node") or not scanner_js.exists():
        print("命令行扫描需要 node 与 security/scanner.js；不带参数运行 `aos security` 可直接在浏览器离线体检。", file=sys.stderr)
        return 1

    chunks = []
    for f in a.files:
        p = Path(f)
        if not p.exists():
            print(f"跳过不存在的文件：{f}", file=sys.stderr)
            continue
        chunks.append(p.read_text(encoding="utf-8", errors="replace"))
    combined = "\n\n".join(chunks)
    js = (
        "const s = require(process.argv[1]);"
        "const txt = process.argv[2];"
        "const res = s.analyzeAll({skillText:txt,secretText:txt,autoText:txt,dbText:txt,answers:{services:[],binding:'local',auth:'yes',approve:'ask',rls:'on'},liveResult:null});"
        "console.log(JSON.stringify(res));"
    )
    r = subprocess.run(["node", "-e", js, str(scanner_js), combined], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr.strip(), file=sys.stderr)
        return 1
    results = json.loads(r.stdout)
    total = sum(item.get("score", 0) for item in results)
    print(f"\n  🛡️  Attention OS · AI 安全体检报告（总分 {total}/100）\n")
    for idx, item in enumerate(results, 1):
        status = item.get("status", "")
        mark = "✅" if item.get("score", 0) >= 18 else ("⚠️ " if item.get("score", 0) >= 10 else "🔴")
        print(f"    {mark} 0{idx}. {item.get('title', item.get('id', '')):<14} {item.get('score', 0):>2}/20  ({status})")
        for fnd in item.get("findings", [])[:3]:
            desc = fnd.get("title") or fnd.get("msg") or str(fnd)
            print(f"         └─ {desc}")
    print()
    return 0


def cmd_dash(a) -> int:
    from .dashboard import DEFAULT_RELAY, serve
    relay_url = a.relay or (DEFAULT_RELAY if a.cloud else None)
    serve("0.0.0.0" if a.lan else "127.0.0.1", a.port, relay_url=relay_url)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aos", description="Attention OS — Don't babysit AI. Direct it.")
    p.add_argument("--version", action="version", version=f"aos {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="托管一个 Agent 会话")
    r.add_argument("--name")
    r.add_argument("--worktree", action="store_true", help="在独立 git worktree 中运行")
    r.add_argument("--sleep", action="store_true", help="睡眠模式：自动隔离 worktree + 预算/高危/死循环自动熔断")
    r.add_argument("--max-loops", type=int, default=0, help="死循环熔断阈值（默认睡眠模式下为 3）")
    r.add_argument("--budget", type=float, default=0.0, help="美元预算熔断上限（默认睡眠模式下为 $5.00）")
    r.add_argument("argv", nargs=argparse.REMAINDER)
    r.set_defaults(fn=cmd_run)

    d = sub.add_parser("dash", help="启动驾驶舱")
    d.add_argument("--lan", action="store_true", help="允许局域网（手机）访问")
    d.add_argument("--cloud", action="store_true", help="一键连接默认全球 E2EE 零知识中继")
    d.add_argument("--port", type=int, default=7788)
    d.add_argument("--relay", default=None, help="自定义 E2EE 中继地址，例如 wss://...")
    d.set_defaults(fn=cmd_dash)

    sub.add_parser("ls", help="列出会话").set_defaults(fn=cmd_ls)
    s = sub.add_parser("send", help="向会话发送一行输入")
    s.add_argument("sid")
    s.add_argument("text", nargs="+")
    s.set_defaults(fn=cmd_send)
    sub.add_parser("brief", help="交付简报").set_defaults(fn=cmd_brief)
    sub.add_parser("taste", help="查看 Taste Compiler 个人决策品味画像").set_defaults(fn=cmd_taste)
    sub.add_parser("adapters", help="查看已内置的 Worker Adapters").set_defaults(fn=cmd_adapters)
    sec = sub.add_parser("security", help="打开本地 AI 安全体检，或直接扫描配置文件")
    sec.add_argument("files", nargs="*", help="可选：要扫描的 SKILL.md / mcp.json / .env / settings.json")
    sec.set_defaults(fn=cmd_security)
    sub.add_parser("clean", help="清理已结束的会话").set_defaults(fn=cmd_clean)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
