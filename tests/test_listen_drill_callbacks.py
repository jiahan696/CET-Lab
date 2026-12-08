"""Wiring tests for the drill view: buttons must survive flet's zero-arg callbacks.

``theme.action_button`` wraps user callbacks as ``lambda _e: on_click()`` and
``ft.IconButton``/``ft.TextButton`` pass an event, so a callback declared as
``lambda _e, i=...`` inside an ``action_button`` raises at click time.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

import flet as ft

from cetapp.listening_jobs import ListeningService
from cetapp.listening_split import build_document, build_items, normalize_lines
from cetapp.paperlib import PaperLibrary
from cetapp.views.listen_drill import ListenDrillView


class FakePage:
    def __init__(self) -> None:
        self.width = 1185.0
        self.services: list[Any] = []
        self.tasks: list[tuple[Any, tuple]] = []
        self.dialogs: list[Any] = []

    def run_task(self, handler, *args):
        self.tasks.append((handler, args))
        return None

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> None:
        if self.dialogs:
            self.dialogs.pop()

    def update(self) -> None:
        pass


class FakeStore:
    def asr_model(self) -> str:
        return "base.en"

    def set_asr_model(self, name: str) -> bool:
        return True

    def settings_get(self, key: str, fallback: Any = None) -> Any:
        return fallback


class FakeApp:
    def __init__(self, library: PaperLibrary) -> None:
        self.library = library
        self.store = FakeStore()
        self.page = FakePage()
        self.listening = ListeningService()
        self.notifications: list[tuple[str, str]] = []
        self.rendered = 0

    def notify(self, message: str, tone: str = "info") -> None:
        self.notifications.append((message, tone))

    def rerender(self) -> None:
        self.rendered += 1

    def navigate(self, route: str, **kwargs) -> None:
        pass

    def confirm(self, *args, **kwargs) -> None:
        handler = kwargs.get("on_confirm")
        if handler is not None:
            handler()

    def _delete_paper_soft_or_hard(self, paper: Any) -> None:
        # v1.3.0：listen_drill 删除试卷走 app 的软删除入口；测试环境直接物理删除
        self.library.delete_imported(paper.get("paper", {}).get("id", ""))


def _segments() -> list[dict]:
    return [
        {"start": 0.0, "end": 4.0, "text": "Section A, Directions."},
        {"start": 4.0, "end": 6.0, "text": "Conversation 1"},
        {"start": 6.0, "end": 150.0, "text": "Good morning, thanks for coming in today."},
        {"start": 150.0, "end": 155.0, "text": "Questions 1-4 are based on the conversation."},
        {"start": 155.0, "end": 200.0, "text": "Question 1. What is the man going to do?"},
        {"start": 200.0, "end": 202.0, "text": "Conversation 2"},
        {"start": 202.0, "end": 340.0, "text": "Next, another conversation about travel."},
    ]


def _walk(control: Any):
    yield control
    for attr in ("content", "controls"):
        child = getattr(control, attr, None)
        if isinstance(child, list):
            for item in child:
                if isinstance(item, ft.Control):
                    yield from _walk(item)
        elif isinstance(child, ft.Control):
            yield from _walk(child)


def _find_clickable(root: Any, label: str):
    for control in _walk(root):
        on_click = getattr(control, "on_click", None)
        if on_click is None:
            continue
        texts = [
            child.value
            for child in _walk(control)
            if isinstance(child, ft.Text) and isinstance(child.value, str)
        ]
        if label in texts:
            return control
    return None


class DrillViewCallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        audio = self.root / "source.mp3"
        audio.write_bytes(b"fake audio")
        self.library = PaperLibrary(self.root)
        paper = {
            "schema": "cet-glass-paper/v1",
            "paper": {"id": "p1", "title": "Demo", "level": "CET-6", "duration_sec": 100},
            "listening": {"id": "listening", "title": "Listening", "audio": "listening.mp3", "sections": []},
            "reading": {"passages": []},
            "writing": {},
            "translation": {},
        }
        self.paper = self.library.save_imported(paper, audio_source=audio)
        items = build_items(normalize_lines(_segments()))
        document = build_document(
            "p1", "listening.mp3", "sha", 340.0, {"model": "base.en", "name": "faster-whisper"}, items
        )
        self.library.save_segments(self.paper, document, edited=False)
        self.app = FakeApp(self.library)
        self.view = ListenDrillView(self.app)
        self.view._load_items(self.paper)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_play_button_callback_takes_no_event(self) -> None:
        card = self.view._item_card(self.paper, self.view._items[0])
        button = _find_clickable(card, "精听")
        self.assertIsNotNone(button, "精听 button not found in the item card")
        # flet's action_button wrapper passes an event; the inner callback must
        # still be callable with zero arguments.
        button.on_click(None)
        self.assertEqual(self.view._playing_id, self.view._items[0]["id"])
        self.assertIsNotNone(self.view._playing_range)
        self.assertTrue(self.app.page.tasks, "play task was not scheduled")

    def test_toolbar_buttons_are_zero_arg(self) -> None:
        toolbar = self.view._toolbar([self.paper], self.paper)
        for label in ("导入试卷", "删除切分", "删除此卷"):
            button = _find_clickable(toolbar, label)
            self.assertIsNotNone(button, f"{label} button not found")

    def test_clear_segments_removes_cache(self) -> None:
        self.view._clear_segments(self.paper)
        self.assertIsNone(self.library.load_segments(self.paper))
        self.assertEqual(self.view._items, [])

    def test_delete_paper_removes_paper_dir(self) -> None:
        self.view._delete_paper(self.paper)
        self.assertIsNone(self.library.get("p1"))


if __name__ == "__main__":
    unittest.main()
