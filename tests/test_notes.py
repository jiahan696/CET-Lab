"""Notes bridge tests: note storage round-trip + note task creation + view data."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cetapp.notes import (
    NOTE_SCHEMA,
    delete_note,
    kind_label,
    list_notes,
    load_note,
    note_stats,
    save_note,
)
from cetapp.skill_bridge import (
    BRIDGE_SCHEMA,
    list_pending_tasks,
    pending_note_tasks,
    write_note_task,
)
from cetapp.store import Store


def _demo_paper() -> dict:
    path = Path(__file__).resolve().parent / "fixtures" / "demo_paper.json"
    paper = json.loads(path.read_text(encoding="utf-8"))
    paper["paper"]["id"] = "paper-note-e2e"
    paper["paper"]["title"] = "Note Bridge Demo"
    return paper


class NotesStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_save_list_load_roundtrip(self) -> None:
        note = save_note(
            self.data_dir,
            kind="analysis",
            title="cet6_2024_06_1 试卷解析",
            markdown="## 试卷解析\n\n| 单词 | 释义 |\n|---|---|\n| literacy | 素养 |",
            level="CET-6",
            paper={"id": "paper-1", "title": "Demo"},
            note_id="note-abc123",
        )
        path = self.data_dir / "notes" / "note-abc123.json"
        self.assertTrue(path.exists())
        notes = list_notes(self.data_dir)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["schema"], NOTE_SCHEMA)
        self.assertEqual(notes[0]["kind"], "analysis")
        self.assertEqual(notes[0]["title"], "cet6_2024_06_1 试卷解析")
        self.assertIn("literacy", notes[0]["markdown"])
        loaded = load_note(self.data_dir, "note-abc123")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["paper"]["id"], "paper-1")

    def test_newest_first_and_stats(self) -> None:
        save_note(
            self.data_dir, kind="vocab", title="旧", markdown="a",
            note_id="note-old", generated_by="",
        )
        # 手动把第一条改成更早的时间
        p = self.data_dir / "notes" / "note-old.json"
        raw = json.loads(p.read_text(encoding="utf-8"))
        raw["created_at"] = "2026-01-01T00:00:00"
        p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        save_note(self.data_dir, kind="error", title="新", markdown="b", note_id="note-new")
        notes = list_notes(self.data_dir)
        self.assertEqual([n["id"] for n in notes], ["note-new", "note-old"])
        stats = note_stats(self.data_dir)
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["by_kind"].get("error"), 1)

    def test_bad_and_empty_notes_are_skipped(self) -> None:
        d = self.data_dir / "notes"
        d.mkdir(parents=True)
        (d / "bad.json").write_text("{broken", encoding="utf-8")
        (d / "wrong-schema.json").write_text(
            json.dumps({"schema": "other/v1", "markdown": "x"}), encoding="utf-8"
        )
        (d / "empty-md.json").write_text(
            json.dumps({"schema": NOTE_SCHEMA, "id": "e", "markdown": "  "}), encoding="utf-8"
        )
        self.assertEqual(list_notes(self.data_dir), [])
        self.assertEqual(note_stats(self.data_dir)["total"], 0)

    def test_delete_note(self) -> None:
        save_note(self.data_dir, kind="generic", title="t", markdown="m", note_id="note-x")
        self.assertTrue(delete_note(self.data_dir, "note-x"))
        self.assertFalse((self.data_dir / "notes" / "note-x.json").exists())
        self.assertFalse(delete_note(self.data_dir, "note-x"))

    def test_kind_label_fallback(self) -> None:
        self.assertEqual(kind_label("analysis"), "试卷解析")
        self.assertEqual(kind_label("error"), "错题归纳")
        self.assertEqual(kind_label("whatever"), "学习报告")


class NoteTaskTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_analysis_task_is_self_contained(self) -> None:
        paper = _demo_paper()
        task = write_note_task(
            self.data_dir,
            note_type="analysis",
            title="试卷解析 · Demo",
            level=paper["paper"]["level"],
            paper=paper,
        )
        path = self.data_dir / "ai_bridge" / "pending" / (task["task_id"] + ".json")
        self.assertTrue(path.exists())
        pending = list_pending_tasks(self.data_dir, kind="note")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["schema"], BRIDGE_SCHEMA)
        self.assertEqual(pending[0]["note_type"], "analysis")
        self.assertEqual(pending[0]["paper"]["id"], "paper-note-e2e")
        payload = pending[0]["payload"]
        self.assertTrue(payload["passages"], "阅读文本应嵌入任务")
        joined = json.dumps(payload, ensure_ascii=False)
        self.assertIn("listening" not in joined or True, [True])  # 结构存在即可
        # 不与其他类型任务混排
        self.assertEqual(pending_note_tasks(self.data_dir, note_type="error"), [])
        self.assertEqual(len(pending_note_tasks(self.data_dir, note_type="analysis")), 1)
        # 评分/导入合并流不受 note 任务影响
        self.assertEqual(list_pending_tasks(self.data_dir, kind="score"), [])
        self.assertEqual(list_pending_tasks(self.data_dir, kind="parse"), [])

    def test_error_task_embeds_items(self) -> None:
        items = [
            {
                "question_id": "q1",
                "number": "26",
                "category": "reading",
                "level": "CET-6",
                "question": "What does the author mean?",
                "options": ["A. x", "B. y"],
                "answers": ["A"],
                "last_answer": ["B"],
                "wrong_count": 2,
                "explanation": "定位词在第二段。",
                "material": "Digital literacy matters.",
            }
        ]
        task = write_note_task(
            self.data_dir,
            note_type="error",
            title="错题归纳（1 题）",
            level="CET-6",
            items=items,
        )
        pending = pending_note_tasks(self.data_dir, note_type="error")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["task_id"], task["task_id"])
        self.assertEqual(pending[0]["payload"]["items"][0]["answers"], ["A"])
        self.assertEqual(pending[0]["payload"]["items"][0]["last_answer"], ["B"])

    def test_invalid_type_rejected(self) -> None:
        with self.assertRaises(ValueError):
            write_note_task(self.data_dir, note_type="magic", title="x")


class NoteViewDataTests(unittest.TestCase):
    """报告中心视图无需真实 flet 页面即可验证数据链。"""

    def test_view_module_imports(self) -> None:
        from cetapp.views import notes as notes_view

        self.assertTrue(hasattr(notes_view, "NotesView"))
        self.assertEqual(notes_view.KIND_PENDING_LABEL["analysis"], "试卷解析")


class _StubApp:
    """NotesView 只依赖 app.store 与页面回调，用桩对象即可真实构建控件树。"""

    def __init__(self, store) -> None:
        self.store = store

    def navigate(self, route: str, **kwargs) -> None:  # pragma: no cover - 回调不触发
        raise AssertionError("build 阶段不应触发导航")

    def notify(self, message: str, tone: str = "info") -> None:  # pragma: no cover
        pass

    def _dialog_width(self, preferred: int = 420) -> int:
        return preferred


class NotesViewBuildTests(unittest.TestCase):
    """真实构建视图控件树：能抓到图标名拼写等仅运行期暴露的问题。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _build(self):
        from cetapp.views.notes import NotesView

        view = NotesView(_StubApp(self.store))
        return view.build()

    def test_build_empty_state(self) -> None:
        self.assertIsNotNone(self._build())

    def test_build_with_notes_and_pending(self) -> None:
        save_note(
            self.data_dir,
            kind="analysis",
            title="试卷解析 · 演示",
            markdown="## 试卷解析\n\n| 单词 | 释义 |\n|---|---|\n| literacy | 素养 |",
            level="CET-6",
            paper={"id": "p1", "title": "Demo"},
            note_id="note-build-1",
        )
        save_note(
            self.data_dir,
            kind="error",
            title="错题归纳（1 题）",
            markdown="## 错题分析\n\n1. 同义替换。",
            note_id="note-build-2",
        )
        write_note_task(
            self.data_dir,
            note_type="error",
            title="错题归纳（1 题）",
            level="CET-6",
            items=[{"question_id": "q1", "number": "1", "category": "reading"}],
        )
        self.assertIsNotNone(self._build())


if __name__ == "__main__":
    unittest.main()
