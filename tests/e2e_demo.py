"""端到端测试：真实 PTY 托管 fake_agent，模拟「人在手机上拍板」的完整闭环。

运行：python3 tests/e2e_demo.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["AOS_HOME"] = tempfile.mkdtemp(prefix="aos-e2e-")
os.environ["FAKE_FAST"] = "1"
sys.path.insert(0, str(ROOT))

from aos import store  # noqa: E402
from aos.dashboard import act, brief  # noqa: E402


def wait_for(pred, timeout=20, what=""):
    end = time.time() + timeout
    while time.time() < end:
        for s in store.list_sessions():
            r = pred(s)
            if r:
                return s, r
        time.sleep(0.2)
    raise AssertionError(f"超时：{what}\n{json.dumps(store.list_sessions(), ensure_ascii=False, indent=1)[:3000]}")


def card_of(kind):
    return lambda s: next((c for c in s.get("cards", []) if c["kind"] == kind), None)


proc = subprocess.Popen([sys.executable, str(ROOT / "bin/aos"), "run", "--name", "demo", "--",
                         sys.executable, str(ROOT / "examples/fake_agent.py")],
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
t0 = time.time()

# 1) 高危权限菜单 → 应生成 high 风险决策卡，推荐「No」
s, c = wait_for(card_of("permission"), what="权限决策卡")
print(f"✓ [{time.time()-t0:4.1f}s] 决策卡：{c['title']} | 风险={c['risk']} | 选项={[o['label'] for o in c['options']]}")
assert c["risk"] == "high", c
assert c["options"][-1]["recommended"]
# 远程选择第 1 项（Yes）
assert act({"sid": s["id"], "card_id": c["id"], "option": 0}, "remote")["ok"]
print("✓ 远程拍板：选择 Yes")

# 2) 高危命令粘性告警（rm -rf 出现在输出中）
s, c = wait_for(card_of("danger"), what="高危告警卡")
print(f"✓ [{time.time()-t0:4.1f}s] 高危告警：{c['question']} ← {c['context'][0]}")
act({"sid": s["id"], "card_id": c["id"], "option": 0}, "remote")

# 3) 死循环告警
s, c = wait_for(card_of("loop"), timeout=30, what="死循环告警")
print(f"✓ [{time.time()-t0:4.1f}s] 死循环告警：{c['question']}")
act({"sid": s["id"], "card_id": c["id"], "option": 0}, "remote")

# 4) 自由问答 → 远程文字回复 B
s, c = wait_for(lambda s: next((c for c in s.get("cards", []) if c["kind"] in ("question", "permission") and "方案" in c["question"]), None),
                timeout=30, what="架构问题卡")
print(f"✓ [{time.time()-t0:4.1f}s] 问题卡：{c['question']} | 上下文={c['context']}")
act({"sid": s["id"], "card_id": c["id"], "text": "B"}, "remote")
print("✓ 远程回复：B")

# 5) 完成
proc.wait(timeout=30)
out = proc.stdout.read().decode(errors="replace")
assert "采用方案 B" in out, out[-800:]
s, _ = wait_for(lambda s: s["state"] == "done", what="完成状态")
b = brief()
dec = store.read_decisions()
print(f"✓ [{time.time()-t0:4.1f}s] 会话完成：退出码 {s['exit_code']}，累计阻塞 {s['waited_sec']}s")
print(f"✓ 简报：{b}")
print(f"✓ 已沉淀 {len(dec)} 条 Taste 决策样本，示例：{json.dumps(dec[0], ensure_ascii=False)[:200]}")
print("\n全部通过 ✅")
