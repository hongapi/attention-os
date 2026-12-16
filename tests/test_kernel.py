"""单元测试：状态识别器与决策蒸馏器。运行：python3 -m unittest discover tests"""

import time
import unittest

from aos.detector import Detector, menu_options, strip_ansi
from aos.distiller import DOWN, ENTER, build_waiting_card
from aos import taste


def feed(det: Detector, text: str) -> None:
    det.feed(text.encode())


class DetectorTest(unittest.TestCase):
    def test_strip_ansi_keeps_text(self):
        self.assertEqual(strip_ansi("\x1b[31mError\x1b[0m: x").strip(), "Error: x")

    def test_running_while_output_flows(self):
        d = Detector()
        feed(d, "doing stuff\r\n")
        self.assertEqual(d.classify(), "running")

    def test_waiting_on_menu_after_silence(self):
        d = Detector()
        feed(d, "Do you want to proceed?\r\n \x1b[36m❯\x1b[0m 1. Yes\r\n   2. No\r\n")
        self.assertEqual(d.classify(time.time() + 2), "waiting")

    def test_waiting_on_yn(self):
        d = Detector()
        feed(d, "Overwrite file? [y/N] ")
        self.assertEqual(d.classify(time.time() + 2), "waiting")

    def test_plain_numbered_list_is_not_menu(self):
        self.assertEqual(menu_options(["Steps:", "2. build", "3. test"]), [])

    def test_idle_after_long_silence(self):
        d = Detector()
        feed(d, "All done.\r\n")
        self.assertEqual(d.classify(time.time() + 60), "idle")

    def test_danger_alert_once(self):
        d = Detector()
        feed(d, "$ rm -rf build/\r\n$ rm -rf build/\r\n")
        kinds = [a["kind"] for a in d.pending_alerts]
        self.assertEqual(kinds.count("danger"), 1)

    def test_pty_crcrlf_line_endings(self):
        d = Detector()
        feed(d, "line one\r\r\nline two\r\r\n")
        self.assertEqual(list(d.lines), ["line one", "line two"])

    def test_choice_card(self):
        d = Detector()
        feed(d, "你想用哪个方案？(A/B) ")
        self.assertEqual(d.classify(time.time() + 2), "waiting")
        c = build_waiting_card("x", d.screen_tail())
        self.assertEqual([o["keys"] for o in c["options"]], ["A\r", "B\r"])

    def test_spinner_redraw_not_duplicated(self):
        d = Detector()
        feed(d, "\r⠋ Thinking…\r⠙ Thinking…\r\x1b[2KDone\r\n")
        self.assertEqual(list(d.lines)[-1], "Done")


class DistillerTest(unittest.TestCase):
    def test_menu_card_uses_arrow_keys(self):
        tail = ["Bash command", "rm -rf build/", "Do you want to proceed?", "❯ 1. Yes", "2. Yes, always", "3. No"]
        c = build_waiting_card("claude", tail)
        self.assertEqual(c["kind"], "permission")
        self.assertEqual(c["risk"], "high")
        self.assertEqual([o["keys"] for o in c["options"]], [ENTER, DOWN + ENTER, DOWN * 2 + ENTER])
        # 高危时推荐最保守的最后一项
        self.assertTrue(c["options"][-1]["recommended"])
        self.assertIn("rm -rf build/", c["context"])

    def test_yn_card(self):
        c = build_waiting_card("codex", ["Apply patch? (y/n)"])
        self.assertEqual([o["keys"] for o in c["options"]], ["y\r", "n\r"])
        self.assertEqual(c["risk"], "medium")

    def test_old_menu_does_not_leak_into_new_question(self):
        tail = [
            "rm -rf build/",
            "Do you want to proceed?",
            "❯ 1. Yes",
            "2. No",
            "→ 用户选择：1",
            "Error: Test failed",
            "我发现两种缓存方案：",
            "A) 写穿透缓存",
            "B) 事件溯源",
            "你想用哪个方案？(A/B)",
        ]
        c = build_waiting_card("claude", tail)
        self.assertEqual(c["kind"], "question")
        self.assertEqual(c["risk"], "low")
        self.assertEqual([o["label"] for o in c["options"]], ["A", "B"])
        self.assertEqual([o["keys"] for o in c["options"]], ["A\r", "B\r"])


class TasteCompilerTest(unittest.TestCase):
    def test_profile_and_annotate(self):
        history = [
            {"source": "remote", "risk": "high", "question": "Do you want to proceed?", "choice": "No", "latency_sec": 4.0},
            {"source": "remote", "risk": "high", "question": "Do you want to proceed?", "choice": "No", "latency_sec": 6.0},
            {"source": "local", "risk": "low", "question": "你想用哪个方案？(A/B)", "choice": "A", "latency_sec": 3.0},
            {"source": "remote", "risk": "low", "question": "你想用哪个方案？(A/B)", "choice": "A", "latency_sec": 2.0},
            {"source": "remote", "risk": "low", "question": "你想用哪个方案？(A/B)", "choice": "A", "latency_sec": 5.0},
        ]
        p = taste.profile(history)
        self.assertEqual(p["total"], 5)
        self.assertEqual(p["high_risk_conservative_ratio"], 1.0)
        self.assertIn("审慎", p["style_label"])

        card = build_waiting_card("claude", ["你想用哪个方案？(A/B)"])
        annotated = taste.annotate_card(card, history)
        self.assertIn("Taste 匹配", annotated.get("taste_note", ""))
        self.assertTrue(annotated.get("auto_eligible"))
        self.assertTrue(annotated["options"][0]["recommended"])


if __name__ == "__main__":
    unittest.main()
