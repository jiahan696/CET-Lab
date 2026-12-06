from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cetapp.listening_jobs import STATE_CANCELLED, STATE_DONE, STATE_ERROR, ListeningService
from cetapp.listening_media import ModelError
from cetapp.listening_split import build_document, build_items, normalize_lines
from cetapp.paperlib import PaperLibrary


def _paper(paper_id: str) -> dict:
    return {
        "schema": "cet-glass-paper/v1",
        "paper": {"id": paper_id, "title": "Demo", "level": "CET-6", "duration_sec": 100},
        "listening": {"id": "listening", "title": "Listening", "audio": "listening.mp3", "sections": []},
        "reading": {"passages": []},
        "writing": {},
        "translation": {},
    }


def _segments():
    return [
        {"start": 0.0, "end": 4.0, "text": "Section A, Directions."},
        {"start": 4.0, "end": 6.0, "text": "Conversation 1"},
        {"start": 6.0, "end": 150.0, "text": "Good morning, thanks for coming in today."},
        {"start": 150.0, "end": 155.0, "text": "Questions 1-4 are based on the conversation."},
        {"start": 155.0, "end": 200.0, "text": "Question 1. What is the man going to do?"},
        {"start": 200.0, "end": 202.0, "text": "Conversation 2"},
        {"start": 202.0, "end": 340.0, "text": "Next we have another conversation about travel."},
    ]


class PaperSegmentsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.audio = self.root / "source.mp3"
        self.audio.write_bytes(b"fake audio bytes")
        self.library = PaperLibrary(self.root)
        self.paper = self.library.save_imported(_paper("p1"), audio_source=self.audio)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_save_and_load_roundtrip(self) -> None:
        items = build_items(normalize_lines(_segments()))
        doc = build_document("p1", "listening.mp3", "sha", 340.0, {"model": "small.en"}, items)
        path = self.library.save_segments(self.paper, doc)
        self.assertTrue(path.is_file())
        loaded = self.library.load_segments(self.paper)
        assert loaded is not None
        self.assertEqual(loaded["schema"], "cet-glass-listening/v1")
        self.assertTrue(loaded["edited"])
        self.assertEqual([i["label"] for i in loaded["items"]], [i["label"] for i in items])

    def test_clear_segments_removes_cache_only(self) -> None:
        items = build_items(normalize_lines(_segments()))
        doc = build_document("p1", "listening.mp3", "sha", 340.0, {"model": "small.en"}, items)
        self.library.save_segments(self.paper, doc)
        self.assertTrue(self.library.clear_segments(self.paper))
        self.assertIsNone(self.library.load_segments(self.paper))
        self.assertFalse(self.library.clear_segments(self.paper))
        # the paper itself is untouched
        self.assertIsNotNone(self.library.get("p1"))
        self.assertIsNotNone(self.library.audio_path(self.library.get("p1")))

    def test_state_is_none_before_saving(self) -> None:
        self.assertIsNone(self.library.load_segments(self.paper))

    def test_builtin_paper_has_no_segments_path(self) -> None:
        builtin = {"_builtin": True, "_path": "whatever/paper.json", "paper": {"id": "demo"}}
        self.assertIsNone(self.library.segments_path(builtin))
        with self.assertRaises(ValueError):
            self.library.save_segments(builtin, {})

    def test_papers_with_audio(self) -> None:
        ids = [p["paper"]["id"] for p in self.library.papers_with_audio()]
        self.assertIn("p1", ids)

    def test_corrupt_segments_file_is_ignored(self) -> None:
        path = self.library.segments_path(self.paper)
        assert path is not None
        path.write_text("{not json", encoding="utf-8")
        self.assertIsNone(self.library.load_segments(self.paper))


class JobTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.audio = self.root / "listening.mp3"
        self.audio.write_bytes(b"fake audio bytes")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_job_completes_with_items(self) -> None:
        service = ListeningService(data_dir=self.root)
        job = service.start("p1", self.audio, "base.en", transcriber=lambda _pcm: _segments())
        self.assertTrue(job.wait(5))
        self.assertEqual(job.state, STATE_DONE)
        assert job.document is not None
        self.assertEqual(len(job.document["items"]), 2)
        self.assertEqual(job.document["paper_id"], "p1")
        self.assertEqual(job.document["engine"]["model"], "base.en")
        self.assertEqual(job.progress["percent"], 100.0)

    def test_transcriber_failure_marks_error(self) -> None:
        def boom(_pcm):
            raise ValueError("bad audio")

        service = ListeningService(data_dir=self.root)
        job = service.start("p2", self.audio, "base.en", transcriber=boom)
        self.assertTrue(job.wait(5))
        self.assertEqual(job.state, STATE_ERROR)
        self.assertIn("bad audio", job.error or "")

    def test_cancellation_is_reported(self) -> None:
        def cancelled(_pcm):
            raise ModelError("cancelled")

        service = ListeningService(data_dir=self.root)
        job = service.start("p3", self.audio, "base.en", transcriber=cancelled)
        self.assertTrue(job.wait(5))
        self.assertEqual(job.state, STATE_CANCELLED)
        self.assertIsNone(job.error)

    def test_running_job_is_reused(self) -> None:
        service = ListeningService(data_dir=self.root)
        gate = __import__("threading").Event()

        def slow(_pcm):
            gate.wait(5)
            return _segments()

        first = service.start("p4", self.audio, "base.en", transcriber=slow)
        second = service.start("p4", self.audio, "base.en", transcriber=slow)
        self.assertIs(first, second)
        gate.set()
        self.assertTrue(first.wait(5))

    def test_forget_clears_finished_job(self) -> None:
        service = ListeningService(data_dir=self.root)
        job = service.start("p5", self.audio, "base.en", transcriber=lambda _pcm: _segments())
        self.assertTrue(job.wait(5))
        service.forget("p5")
        self.assertIsNone(service.job("p5"))


if __name__ == "__main__":
    unittest.main()
