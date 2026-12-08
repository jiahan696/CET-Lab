"""TeleAgent bridge tests: pending tasks, done scoring, history merge round-trip."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cetapp.paperlib import PaperLibrary
from cetapp.skill_bridge import (
    BRIDGE_SCHEMA,
    DEEPLINK_OPEN,
    TRIGGER_BRIDGE,
    _set_clipboard_text_windows,
    list_pending_tasks,
    merge_done_papers,
    merge_done_scores,
    wake_teleagent,
    write_done,
    write_parse_task,
    write_score_task,
)
from cetapp.store import Store


def _record(store: Store, *, with_task: str | None = None) -> dict:
    record = {
        "id": "rec-1",
        "paper_id": "paper-1",
        "score": 0.0,
        "sections": {
            "listening": 100.0,
            "reading": 120.0,
            "writing": 0.0,
            "translation": 0.0,
        },
        "writing": {"kind": "writing", "score_15": 0, "score_106": 0, "feedback": ""},
        "translation": {"kind": "translation", "score_15": 0, "score_106": 0, "feedback": ""},
        "ai_scoring_error": "AI 未配置",
        "completed_at": "2026-12-06T10:00:00",
    }
    if with_task:
        record["bridge_task_id"] = with_task
        record["bridge_pending"] = True
    store.data["history"].append(record)
    store.save()
    return record


class BridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write_task(self) -> dict:
        return write_score_task(
            self.data_dir,
            level="CET-6",
            paper_id="paper-1",
            paper_title="Synthetic Paper",
            writing_prompt="Write an essay on technology.",
            writing_answer="Technology changes everything around us.",
            word_limit=(150, 200),
            translation_prompt="中国的科技创新取得了成就。",
            translation_answer="China has made progress in technology.",
            translation_reference="",
        )

    def test_write_and_list_pending(self) -> None:
        task = self._write_task()
        path = self.data_dir / "ai_bridge" / "pending" / (task["task_id"] + ".json")
        self.assertTrue(path.exists())
        pending = list_pending_tasks(self.data_dir)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["schema"], BRIDGE_SCHEMA)
        self.assertEqual(pending[0]["writing"]["answer"], "Technology changes everything around us.")
        self.assertEqual(pending[0]["writing"]["word_limit"], [150, 200])
        self.assertIn("15 分制", pending[0]["writing"]["scoring"])

    def test_merge_updates_history_and_recomputes_score(self) -> None:
        task = self._write_task()
        record = _record(self.store, with_task=task["task_id"])
        done_path = write_done(
            self.data_dir,
            task["task_id"],
            writing={"score_15": 12, "feedback": "结构清晰", "strengths": ["词汇多样"]},
            translation={"score_15": 9.5, "feedback": "信息完整"},
        )
        self.assertTrue(done_path.exists())
        merged, updated = merge_done_scores(self.store, self.data_dir)
        self.assertEqual(merged, 1)
        self.assertEqual(len(updated), 1)
        fresh = self.store.history()[0]
        expected_w = round(12.0 / 15.0 * 106.5, 1)
        expected_t = round(9.5 / 15.0 * 106.5, 1)
        self.assertEqual(fresh["writing"]["score_15"], 12.0)
        self.assertAlmostEqual(fresh["writing"]["score_106"], expected_w, places=1)
        self.assertEqual(fresh["translation"]["score_15"], 9.5)
        self.assertAlmostEqual(fresh["translation"]["score_106"], expected_t, places=1)
        self.assertAlmostEqual(fresh["score"], 100.0 + 120.0 + expected_w + expected_t, places=1)
        self.assertTrue(fresh["bridge_scored"])
        self.assertNotIn("ai_scoring_error", fresh)
        # done file moved to archive, pending remains for bookkeeping
        self.assertFalse(done_path.exists())
        archive = self.data_dir / "ai_bridge" / "archive" / (task["task_id"] + ".json")
        self.assertTrue(archive.exists())

    def test_unmatched_done_is_archived_without_merge(self) -> None:
        task = self._write_task()
        _record(self.store, with_task="other-task-id")
        write_done(
            self.data_dir,
            task["task_id"],
            writing={"score_15": 14},
            translation=None,
        )
        merged, updated = merge_done_scores(self.store, self.data_dir)
        self.assertEqual(merged, 0)
        self.assertEqual(updated, [])
        fresh = self.store.history()[0]
        self.assertAlmostEqual(fresh["score"], 0.0)

    def test_clamped_scores_and_partial_payloads(self) -> None:
        task = self._write_task()
        _record(self.store, with_task=task["task_id"])
        write_done(
            self.data_dir,
            task["task_id"],
            writing={"score_15": 99},
            translation={"score_15": -3},
        )
        merged, _ = merge_done_scores(self.store, self.data_dir)
        self.assertEqual(merged, 1)
        fresh = self.store.history()[0]
        self.assertEqual(fresh["writing"]["score_15"], 15.0)
        self.assertEqual(fresh["writing"]["score_106"], 106.5)
        self.assertEqual(fresh["translation"]["score_15"], 0.0)


class ParseBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")
        self.library = PaperLibrary(self.data_dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _demo_paper(self) -> dict:
        path = Path(__file__).resolve().parent / "fixtures" / "demo_paper.json"
        paper = json.loads(path.read_text(encoding="utf-8"))
        paper["paper"]["id"] = "paper-parse-e2e"
        return paper

    def test_write_and_list_parse_task(self) -> None:
        task = write_parse_task(
            self.data_dir,
            title="Scanned Paper",
            level="CET-6",
            duration_sec=7800,
            question_pdf=r"E:\some\upload.pdf",
            answer_pdf=r"E:\some\ans.pdf",
            audio_path=None,
            reason="ValueError: 未能识别答案",
        )
        path = self.data_dir / "ai_bridge" / "pending" / (task["task_id"] + ".json")
        self.assertTrue(path.exists())
        pending = list_pending_tasks(self.data_dir, kind="parse")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["files"]["question_pdf"], r"E:\some\upload.pdf")
        self.assertEqual(pending[0]["paper"]["duration_sec"], 7800)
        # score-only listing must not include the parse task
        self.assertEqual(list_pending_tasks(self.data_dir, kind="score"), [])

    def test_merge_done_paper_enters_library(self) -> None:
        task = write_parse_task(
            self.data_dir, title="Scanned", level="CET-6", duration_sec=7800,
            question_pdf="x.pdf",
        )
        paper = self._demo_paper()
        done = {
            "schema": BRIDGE_SCHEMA,
            "kind": "parse",
            "task_id": task["task_id"],
            "audio_path": "",
            "paper": paper,
        }
        done_dir = self.data_dir / "ai_bridge" / "done"
        done_dir.mkdir(parents=True, exist_ok=True)
        (done_dir / (task["task_id"] + ".json")).write_text(
            json.dumps(done, ensure_ascii=False), encoding="utf-8"
        )
        merged, papers = merge_done_papers(self.library, self.data_dir)
        self.assertEqual(merged, 1)
        self.assertIsNotNone(self.library.get("paper-parse-e2e"))
        # done file archived
        self.assertFalse((done_dir / (task["task_id"] + ".json")).exists())
        archive = self.data_dir / "ai_bridge" / "archive" / (task["task_id"] + ".json")
        self.assertTrue(archive.exists())

    def test_bad_done_payloads_are_archived_not_merged(self) -> None:
        done_dir = self.data_dir / "ai_bridge" / "done"
        done_dir.mkdir(parents=True, exist_ok=True)
        # broken json
        (done_dir / "parse-broken.json").write_text("{broken", encoding="utf-8")
        # wrong schema
        (done_dir / "parse-wrongschema.json").write_text(
            json.dumps({"schema": BRIDGE_SCHEMA, "kind": "parse",
                        "task_id": "t", "paper": {"schema": "other/v9"}}),
            encoding="utf-8",
        )
        merged, papers = merge_done_papers(self.library, self.data_dir)
        self.assertEqual(merged, 0)
        self.assertEqual(papers, [])
        # both archived instead of crashing
        archive = self.data_dir / "ai_bridge" / "archive"
        self.assertTrue((archive / "parse-broken.json").exists())
        self.assertTrue((archive / "parse-wrongschema.json").exists())


class WakeTeleagentTests(unittest.TestCase):
    """wake_teleagent：事件驱动唤醒（deeplink 优先，exe 兜底，剪贴板尽力而为）。"""

    def test_wake_uses_official_deeplink_first(self) -> None:
        with mock.patch("cetapp.skill_bridge.os.startfile") as start:
            result = wake_teleagent(kind="parse")
        start.assert_called_once_with(DEEPLINK_OPEN)
        self.assertTrue(result["launched"])
        self.assertEqual(result["method"], "deeplink")
        self.assertEqual(result["trigger"], TRIGGER_BRIDGE["parse"])

    def test_wake_falls_back_to_exe_launch(self) -> None:
        fake_exe = Path("C:/fake/TeleAgent.exe")
        calls: list[str] = []

        def fake_start(target: str) -> None:
            calls.append(target)
            if target == DEEPLINK_OPEN:
                raise OSError("no protocol handler")

        with mock.patch("cetapp.skill_bridge.os.startfile", side_effect=fake_start), \
                mock.patch("cetapp.skill_bridge.find_teleagent", return_value=fake_exe):
            result = wake_teleagent(kind="score")
        self.assertEqual(calls, [DEEPLINK_OPEN, str(fake_exe)])
        self.assertTrue(result["launched"])
        self.assertEqual(result["method"], "exe")
        self.assertEqual(result["exe"], str(fake_exe))
        self.assertEqual(result["trigger"], TRIGGER_BRIDGE["score"])

    def test_wake_fails_softly_when_no_client(self) -> None:
        with mock.patch("cetapp.skill_bridge.os.startfile", side_effect=OSError("no")), \
                mock.patch("cetapp.skill_bridge.find_teleagent", return_value=None):
            result = wake_teleagent(kind="note")
        self.assertFalse(result["launched"])
        self.assertEqual(result["method"], "")
        self.assertEqual(result["trigger"], TRIGGER_BRIDGE["note"])

    def test_task_payloads_carry_trigger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            parse = write_parse_task(
                data_dir, title="T", level="CET-6", duration_sec=7800,
                question_pdf="x.pdf",
            )
            self.assertEqual(parse["trigger"], TRIGGER_BRIDGE["parse"])
            pending = list_pending_tasks(data_dir, kind="parse")
            self.assertEqual(pending[0]["trigger"], TRIGGER_BRIDGE["parse"])

    @unittest.skipUnless(sys.platform == "win32", "Windows clipboard only")
    def test_clipboard_roundtrip(self) -> None:
        text = "处理四六级导入任务"
        # 先占用剪贴板写入，再读回验证（读回用同套 ctypes API）
        self.assertTrue(_set_clipboard_text_windows(text))
        try:
            import ctypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            user32.GetClipboardData.restype = ctypes.c_void_p  # 64 位防截断
            user32.GetClipboardData.argtypes = [ctypes.c_uint]
            kernel32.GlobalLock.restype = ctypes.c_void_p
            kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
            CF_UNICODETEXT = 13
            self.assertTrue(user32.OpenClipboard(0))
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                self.assertTrue(bool(handle))
                locked = kernel32.GlobalLock(handle)
                self.assertTrue(bool(locked))
                try:
                    got = ctypes.wstring_at(locked)
                finally:
                    kernel32.GlobalUnlock(handle)
                self.assertEqual(got, text)
            finally:
                user32.CloseClipboard()
        finally:
            # 降噪：测试结束后清空剪贴板，避免污染用户剪贴板
            _set_clipboard_text_windows("")


if __name__ == "__main__":
    unittest.main()
