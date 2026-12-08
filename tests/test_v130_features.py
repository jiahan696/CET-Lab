"""回收站 / 设置持久化 / paperlib 过滤器 / PDF 导出 / 主题活令牌测试（v1.3.0）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import flet as ft

from cetapp import theme
from cetapp.notes import save_note
from cetapp.paperlib import PaperLibrary
from cetapp.pdf_export import export_note, export_wordbook, export_wrongbook
from cetapp.recycle import (
    empty,
    items,
    put,
    purge,
    purged_paper_ids,
    put_note_file,
    restore,
    restore_note_file,
)
from cetapp.store import Store


class RecycleBinTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_wrong_word_roundtrip(self) -> None:
        item = {"question_id": "q-1", "wrong_count": 2, "last_answer": ["A"]}
        put(self.data_dir, kind="wrong", item_id="q-1", title="错题·q-1", payload=item)
        self.assertEqual(len(items(self.data_dir, kind="wrong")), 1)
        record = restore(self.data_dir, "wrong", "q-1")
        self.assertEqual(record["payload"], item)
        self.assertTrue(self.store.restore_wrong(record["payload"]))
        self.assertIn("q-1", self.store.data["wrongbook"])
        self.assertEqual(items(self.data_dir), [])

        word = {"id": "apple", "term": "apple", "translation": "苹果"}
        put(self.data_dir, kind="word", item_id="apple", title="apple", payload=word)
        record = restore(self.data_dir, "word", "apple")
        self.assertTrue(self.store.restore_word(record["payload"]))
        self.assertIn("apple", self.store.data["wordbook"])

    def test_purge_and_empty(self) -> None:
        put(self.data_dir, kind="wrong", item_id="w1", title="w1", payload={"question_id": "w1"})
        put(self.data_dir, kind="word", item_id="w2", title="w2", payload={})
        self.assertEqual(len(items(self.data_dir)), 2)
        removed = purge(self.data_dir, "wrong", "w1")
        self.assertIsNotNone(removed)
        self.assertEqual(len(items(self.data_dir)), 1)
        self.assertEqual(empty(self.data_dir), 1)
        self.assertEqual(items(self.data_dir), [])

    def test_note_file_roundtrip(self) -> None:
        note = save_note(
            self.data_dir,
            kind="analysis",
            title="试卷解析",
            markdown="# 解析\n\n| 模块 | 正确率 |\n|---|---|\n| 听力 | 80% |",
        )
        moved = put_note_file(self.data_dir, note)
        self.assertIsNotNone(moved)
        self.assertTrue(moved.is_file())
        # notes/ 里已经看不到
        self.assertFalse((self.data_dir / "notes" / f"{note['id']}.json").exists())
        put(self.data_dir, kind="note", item_id=note["id"], title=note["title"], payload={})
        self.assertTrue(restore_note_file(self.data_dir, note["id"]))
        self.assertTrue((self.data_dir / "notes" / f"{note['id']}.json").exists())

    def test_paper_filter_hides_trashed(self) -> None:
        paper_id = "paper-filter-1"
        paper = {
            "schema": "cet-glass-paper/v1",
            "paper": {"id": paper_id, "title": "T", "level": "CET-6",
                      "duration_sec": 600, "created_at": "2026-12-08T00:00:00"},
            "listening": {"sections": []},
            "reading": {"passages": []},
        }
        library = PaperLibrary(self.data_dir)
        library.save_imported(paper)
        self.assertIsNotNone(library.get(paper_id))
        PaperLibrary.set_trash_filter({paper_id})
        library.reload()
        self.assertIsNone(library.get(paper_id))
        # 彻底删除（文件层面），即使被过滤器隐藏
        library.delete_imported(paper_id)
        self.assertFalse((library.imported_dir / paper_id).exists())
        PaperLibrary.set_trash_filter(set())
        library.reload()
        self.assertIsNone(library.get(paper_id))
        self.assertEqual(purged_paper_ids(self.data_dir), set())


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "user_data.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_defaults_and_update(self) -> None:
        settings = self.store.settings()
        self.assertEqual(settings["appearance"], "light")
        self.assertTrue(settings["recycle_enabled"])
        self.assertTrue(self.store.update_settings({"appearance": "dark", "accent": "pink"}))
        fresh = Store(self.store.path).settings()
        self.assertEqual(fresh["appearance"], "dark")
        self.assertEqual(fresh["accent"], "pink")
        self.assertEqual(fresh["font_scale"], 1.0)

    def test_store_restore_wrong_and_word(self) -> None:
        self.assertTrue(
            self.store.restore_wrong({"question_id": "q9", "wrong_count": 1, "last_answer": ["B"]})
        )
        self.assertIn("q9", self.store.data["wrongbook"])
        self.assertTrue(
            self.store.restore_word({"id": "sky", "term": "sky", "translation": "天空"})
        )
        self.assertIn("sky", self.store.data["wordbook"])


class ThemeLiveTokenTests(unittest.TestCase):
    def test_apply_swaps_tokens_and_rebinds_modules(self) -> None:
        old_ink = theme.INK
        tokens = theme.apply(appearance="dark", accent="pink")
        self.assertEqual(theme.INK, tokens["INK"])
        self.assertNotEqual(theme.INK, old_ink)
        # 视图模块（如已加载）中的同名常量被同步改写
        import sys

        for view in ("cetapp.views.wrongbook", "cetapp.app"):
            mod = sys.modules.get(view)
            if mod is not None and "INK" in vars(mod):
                self.assertEqual(getattr(mod, "INK"), theme.INK)
        # 还原，避免污染其他测试
        theme.apply(appearance="light", accent="blue")

    def test_font_scale_patch(self) -> None:
        theme.apply(font_scale=1.3)
        text = ft.Text("x", size=10)
        self.assertAlmostEqual(text.size, 13.0)
        theme.apply(font_scale=1.0)
        text2 = ft.Text("y", size=10)
        self.assertAlmostEqual(text2.size, 10.0)

    def test_invalid_values_fall_back(self) -> None:
        theme.apply(appearance="neon", accent="rainbow", font_scale=99)
        self.assertEqual(theme.state["appearance"], "light")
        self.assertEqual(theme.state["accent"], "blue")
        self.assertEqual(theme.state["font_scale"], 1.0)


class PdfExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _assert_pdf(self, path: Path | None) -> None:
        self.assertIsNotNone(path)
        self.assertTrue(path.exists())
        head = path.read_bytes()[:8]
        self.assertEqual(head[:5], b"%PDF-")
        self.assertGreater(path.stat().st_size, 1024)

    def test_wrongbook_pdf(self) -> None:
        rows = [
            {
                "number": "1",
                "category": "听力",
                "section": "Section A",
                "question": "What does the woman suggest doing tonight?",
                "material": "",
                "options": [("A", "Watching a movie."), ("B", "Studying together."), ("C", "Going shopping.")],
                "correct": ["B"],
                "last_answer": ["A"],
                "wrong_count": 2,
                "redo_count": 1,
                "explanation": "建议一起学习，对应选项 B。",
            }
            for _ in range(3)
        ]
        self._assert_pdf(export_wrongbook(self.data_dir, rows))

    def test_wordbook_pdf(self) -> None:
        words = [
            {
                "term": "resilience",
                "phonetic": "/rɪˈzɪliəns/",
                "part_of_speech": "n.",
                "translation": "韧劲，恢复力",
                "example": "Her resilience carried the team.",
                "added_at": "2026-12-08T01:00:00",
            }
            for _ in range(5)
        ]
        self._assert_pdf(export_wordbook(self.data_dir, words))

    def test_note_pdf_with_markdown(self) -> None:
        note = save_note(
            self.data_dir,
            kind="analysis",
            title="2025年6月六级第一套解析",
            markdown=(
                "# 试卷解析\n\n## 模块得分\n\n| 模块 | 得分 | 满分 |\n|---|---|---|\n"
                "| 听力 | 180 | 248.5 |\n| 阅读 | 165 | 248.5 |\n\n"
                "## 重难点\n\n- ** Section A ** 同义替换是关键\n"
                "- 长难句 *阅读第三篇* 需要断句\n\n> 建议：先精听 Conversation 1。\n"
            ),
            level="CET-6",
        )
        self._assert_pdf(export_note(self.data_dir, note))

    def test_empty_input_returns_none(self) -> None:
        self.assertIsNone(export_wrongbook(self.data_dir, []))
        self.assertIsNone(export_wordbook(self.data_dir, []))


if __name__ == "__main__":
    unittest.main()
