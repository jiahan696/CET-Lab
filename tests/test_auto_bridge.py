"""v1.2.3 auto-bridge tests: score/import watchers merge done files with zero
manual steps (no trigger phrases, no button presses, no agent launch needed)."""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cetapp.paperlib import PaperLibrary
from cetapp.skill_bridge import (
    BRIDGE_SCHEMA,
    write_done,
    write_parse_task,
    write_score_task,
)
from cetapp.store import Store


class _StatusText:
    """弹窗状态行的最小替身。"""

    def __init__(self) -> None:
        self.value = ""

    def update(self) -> None:  # pragma: no cover
        pass


class _StubPage:
    def __init__(self) -> None:
        self.dialogs: list[object] = []

    def pop_dialog(self) -> None:
        if self.dialogs:
            self.dialogs.pop()

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)


class _StubResultView:
    def __init__(self, record_id: str) -> None:
        self.record = {"id": record_id}


class _StubApp:
    def __init__(self, route: str = "result") -> None:
        self.route = route
        self.current_view = None
        self.last_result = None
        self.page = _StubPage()
        self.notifications: list[tuple[str, str]] = []
        self.navigations: list[tuple] = []

    def notify(self, message: str, tone: str = "info") -> None:
        self.notifications.append((tone, message))

    def navigate(self, route: str, **kwargs) -> None:
        self.navigations.append((route, kwargs))


class ScoreWatchTests(unittest.TestCase):
    """交卷转桥后 _watch_score_done 应自动合并 done 评分并刷新结果页。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")
        self.record = {
            "id": "rec-auto-1",
            "paper_id": "paper-1",
            "score": 100.0,
            "sections": {
                "listening": 100.0,
                "reading": 0.0,
                "writing": 0.0,
                "translation": 0.0,
            },
            "writing": {"kind": "writing", "score_15": 0, "score_106": 0, "feedback": ""},
            "translation": {"kind": "translation", "score_15": 0, "score_106": 0, "feedback": ""},
            "ai_scoring_error": "AI 未配置",
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _task_and_record(self) -> str:
        task = write_score_task(
            self.data_dir,
            level="CET-6",
            paper_id="paper-1",
            paper_title="Auto Paper",
            writing_prompt="Write about AI.",
            writing_answer="AI helps people learn.",
            word_limit=(150, 200),
            translation_prompt="人工智能改变生活。",
            translation_answer="AI changes life.",
            translation_reference="",
        )
        self.record["bridge_task_id"] = task["task_id"]
        self.record["bridge_pending"] = True
        self.store.data["history"].append(self.record)
        self.store.save()
        write_done(
            self.data_dir,
            task["task_id"],
            writing={"score_15": 11, "feedback": "结构完整"},
            translation={"score_15": 13, "feedback": "达意"},
        )
        return task["task_id"]

    def _view(self, app: _StubApp):
        from cetapp.views.paper_exam import PaperExamView

        view = PaperExamView.__new__(PaperExamView)
        view.store = self.store
        view.app = app
        return view

    def test_watch_merges_and_refreshes_result_page(self) -> None:
        task_id = self._task_and_record()
        app = _StubApp(route="result")
        app.current_view = _StubResultView("rec-auto-1")
        view = self._view(app)
        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            asyncio.run(view._watch_score_done("rec-auto-1", task_id))
        fresh = self.store.history()[0]
        self.assertTrue(fresh["bridge_scored"])
        self.assertEqual(fresh["writing"]["score_15"], 11.0)
        self.assertEqual(fresh["translation"]["score_15"], 13.0)
        self.assertNotIn("bridge_pending", fresh)
        # last_result 与结果页均已刷新，且给出自动合并提示
        self.assertIsNotNone(app.last_result)
        self.assertEqual(app.last_result["id"], "rec-auto-1")
        self.assertEqual(len(app.navigations), 1)
        self.assertEqual(app.navigations[0][0], "result")
        self.assertTrue(any("已自动合并" in msg for _, msg in app.notifications))

    def test_watch_notifies_history_when_user_left_result_page(self) -> None:
        task_id = self._task_and_record()
        app = _StubApp(route="exam")
        view = self._view(app)
        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            asyncio.run(view._watch_score_done("rec-auto-1", task_id))
        # 已合并入库，但不打扰当前页面：只提示到历史查看，不强制跳转
        self.assertTrue(self.store.history()[0]["bridge_scored"])
        self.assertEqual(app.navigations, [])
        self.assertTrue(any("历史成绩" in msg for _, msg in app.notifications))

    def test_watch_stays_silent_when_record_not_matched(self) -> None:
        task_id = self._task_and_record()
        app = _StubApp(route="result")
        view = self._view(app)
        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            asyncio.run(view._watch_score_done("rec-not-mine", task_id))
        self.assertEqual(app.navigations, [])
        self.assertEqual(app.notifications, [])
        self.assertIsNone(app.last_result)

    def test_watch_exits_when_bridge_dir_disappears(self) -> None:
        task_id = self._task_and_record()
        shutil.rmtree(self.data_dir / "ai_bridge")
        app = _StubApp(route="result")
        view = self._view(app)
        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            asyncio.run(view._watch_score_done("rec-auto-1", task_id))
        self.assertEqual(app.notifications, [])
        self.assertEqual(app.navigations, [])


class ImportWatchTests(unittest.TestCase):
    """导入转桥后 _watch_bridge_done 应自动合并入库、关弹窗并跳转试卷页。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")
        self.library = PaperLibrary(self.data_dir)
        self.app = _StubApp(route="import")
        self.app.library = self.library

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _demo_paper(self) -> dict:
        path = Path(__file__).resolve().parent / "fixtures" / "demo_paper.json"
        paper = json.loads(path.read_text(encoding="utf-8"))
        paper["paper"]["id"] = "paper-auto-import"
        return paper

    def test_watch_auto_merges_parsed_paper(self) -> None:
        from cetapp.views.import_paper import ImportPaperView

        task = write_parse_task(
            self.data_dir,
            title="Auto Import",
            level="CET-6",
            duration_sec=7800,
            question_pdf="q.pdf",
        )
        done_dir = self.data_dir / "ai_bridge" / "done"
        done_dir.mkdir(parents=True, exist_ok=True)
        (done_dir / (task["task_id"] + ".json")).write_text(
            json.dumps(
                {
                    "schema": BRIDGE_SCHEMA,
                    "kind": "parse",
                    "task_id": task["task_id"],
                    "audio_path": "",
                    "paper": self._demo_paper(),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        view = ImportPaperView.__new__(ImportPaperView)
        view.store = self.store
        view.app = self.app
        view._bridge_watch_stop = False
        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            asyncio.run(view._watch_bridge_done(task["task_id"], _StatusText()))
        self.assertIsNotNone(self.library.get("paper-auto-import"))
        self.assertTrue(view._bridge_watch_stop)
        self.assertTrue(any("已自动入库" in msg for _, msg in self.app.notifications))
        self.assertEqual(self.app.navigations[-1][0], "exam")

    def test_watch_stops_when_dialog_closed(self) -> None:
        """用户关掉弹窗（_close_dialog）后轮询必须停止，不得再弹通知。"""
        from cetapp.views.import_paper import ImportPaperView

        task = write_parse_task(
            self.data_dir,
            title="Auto Import 2",
            level="CET-6",
            duration_sec=7800,
            question_pdf="q.pdf",
        )
        view = ImportPaperView.__new__(ImportPaperView)
        view.store = self.store
        view.app = self.app
        view._bridge_watch_stop = False
        view._close_dialog()
        self.assertTrue(view._bridge_watch_stop)
        done_dir = self.data_dir / "ai_bridge" / "done"
        done_dir.mkdir(parents=True, exist_ok=True)
        (done_dir / (task["task_id"] + ".json")).write_text(
            json.dumps(
                {
                    "schema": BRIDGE_SCHEMA,
                    "kind": "parse",
                    "task_id": task["task_id"],
                    "audio_path": "",
                    "paper": self._demo_paper(),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with mock.patch("asyncio.sleep", new_callable=mock.AsyncMock):
            asyncio.run(view._watch_bridge_done(task["task_id"], _StatusText()))
        self.assertEqual(self.app.notifications, [])
        self.assertEqual(self.app.navigations, [])
        # done 文件仍在（未合并），留待启动时自动合并
        self.assertTrue((done_dir / (task["task_id"] + ".json")).exists())


if __name__ == "__main__":
    unittest.main()
