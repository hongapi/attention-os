#!/usr/bin/env python3
"""模拟一个 Claude Code 风格的 Agent，用于演示与端到端测试。

流程：干活 → 请求执行高危命令（方向键菜单）→ 重复报错 3 次 → 问你架构选择 → 完成。
用法：aos run --name demo -- python3 examples/fake_agent.py
"""
import os
import sys
import termios
import time
import tty

FAST = os.environ.get("FAKE_FAST") == "1"
D = 0.05 if FAST else 0.6
OUT = sys.stdout


def say(s=""):
    OUT.write(s + "\r\n")
    OUT.flush()


def spin(label, sec):
    frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    end = time.time() + sec
    i = 0
    while time.time() < end:
        OUT.write(f"\r\x1b[2K\x1b[35m{frames[i % 10]}\x1b[0m {label}… \x1b[2m(esc to interrupt)\x1b[0m")
        OUT.flush()
        time.sleep(0.08)
        i += 1
    OUT.write("\r\x1b[2K")


def read_key():
    ch = os.read(0, 1)
    if ch == b"\x1b":
        ch += os.read(0, 2)
    return ch


def menu(question, options):
    cur = 0
    old = termios.tcgetattr(0)
    tty.setcbreak(0)
    try:
        while True:
            say(f"\x1b[1m{question}\x1b[0m")
            for i, o in enumerate(options):
                mark = "\x1b[36m❯\x1b[0m" if i == cur else " "
                say(f" {mark} {i + 1}. {o}")
            k = read_key()
            if k == b"\x1b[A":
                cur = max(0, cur - 1)
            elif k == b"\x1b[B":
                cur = min(len(options) - 1, cur + 1)
            elif k in (b"\r", b"\n"):
                return cur
            elif k.isdigit() and 1 <= int(k) <= len(options):
                return int(k) - 1
            elif k == b"\x03":
                raise KeyboardInterrupt
            OUT.write(f"\x1b[{len(options) + 1}A\x1b[J")  # 重绘菜单
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, old)


def main():
    say("\x1b[1m╭─ Fake Claude ─────────────────────────╮\x1b[0m")
    say("│ 任务：重构订单状态机并清理构建产物    │")
    say("╰───────────────────────────────────────╯")
    spin("Reading src/order/state.go", 2 * D)
    say("● Read(src/order/state.go) — 412 lines")
    spin("Thinking", 3 * D)
    say("● Update(src/order/state.go) — +86 -41")

    say("")
    say("╭─ Bash command ─────────────────────────╮")
    say("│   rm -rf build/ dist/                  │")
    say("│   清理旧的构建产物                     │")
    say("╰────────────────────────────────────────╯")
    choice = menu("Do you want to proceed?", ["Yes", "Yes, and don't ask again for rm commands", "No, and tell Claude what to do differently"])
    say(f"→ 用户选择：{choice + 1}")
    if choice == 2:
        say("好的，跳过清理。")

    for i in range(3):
        spin("Running go test ./...", 2 * D)
        say(f"\x1b[31mError: TestOrderTransition failed: expected PAID got PENDING (attempt {i + 1})\x1b[0m")
        time.sleep(2.2 if not FAST else 2.1)  # 识别器要求两次计数间隔 ≥ 2 秒

    say("")
    say("我发现两种缓存方案：")
    say("  A) 写穿透缓存：零破坏，改动小")
    say("  B) 事件溯源 + 投影：性能 +30%，改动大")
    OUT.write("你想用哪个方案？(A/B) ")
    OUT.flush()
    ans = sys.stdin.readline().strip() or "A"
    say(f"→ 采用方案 {ans.upper()}")
    spin("Implementing", 3 * D)
    say("✓ 所有测试通过，已提交到分支 aos/demo")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        say("\r\n已被中断")
        sys.exit(130)
