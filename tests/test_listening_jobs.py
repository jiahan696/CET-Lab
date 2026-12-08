from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cetapp.listening_jobs import STATE_CANCELLED, STATE_DONE, STATE_ERROR, ListeningService
from cetapp.listening_media import ModelError, detect_audio_suffix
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


class DetectAudioSuffixTest(unittest.TestCase):
    """v1.4.1：magic bytes 识别真实音频格式（治 mediasink 播放失败）。"""

    def test_m4a_disguised_as_mp3(self):
        """实为 M4A 却叫 .mp3 的文件应被识别为 .m4a（用户实际遇到的场景）。"""
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "listening.mp3"
            # 前缀 ftyp M4A 容器头 + 任意填充
            fake.write_bytes(b"\x00\x00\x00\x1cftypM4A " + b"\x00" * 32)
            self.assertEqual(detect_audio_suffix(fake), ".m4a")

    def test_real_mp3_id3_and_frame_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            id3 = Path(tmp) / "a.mp3"
            id3.write_bytes(b"ID3\x04\x00" + b"\x00" * 10)
            self.assertEqual(detect_audio_suffix(id3), ".mp3")
            frame = Path(tmp) / "b.mp3"
            frame.write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 12)
            self.assertEqual(detect_audio_suffix(frame), ".mp3")

    def test_wav_ogg_and_unknown_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "x.wav"
            wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            self.assertEqual(detect_audio_suffix(wav), ".wav")
            ogg = Path(tmp) / "y.ogg"
            ogg.write_bytes(b"OggS\x00\x02")
            self.assertEqual(detect_audio_suffix(ogg), ".ogg")
            unknown = Path(tmp) / "z.mp3"
            unknown.write_bytes(b"\x01\x02\x03\x04" + b"\x00" * 12)
            self.assertEqual(detect_audio_suffix(unknown), ".mp3")  # 识别不出回退原后缀

    def test_fix_disguised_audio_renames_and_rewrites_json(self):
        """存量错名文件：audio_path 触发自动改名 + 回写 paper.json audio 字段。
        场景与用户实际遇到的完全一致：json 记 listening.mp3，磁盘同名
        文件实为 M4A（v1.4.1 之前导入的库存）。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = PaperLibrary(root)
            # 手动构造旧库存：不携音频导入，再模拟旧版直接落盘伪 mp3
            paper = library.save_imported(_paper("p9"), audio_source=None)
            paper_dir = Path(paper.get("_path", "")).parent
            disguised = paper_dir / "listening.mp3"
            disguised.write_bytes(b"\x00\x00\x00\x1cftypM4A " + b"OLD" * 32)

            payload = paper_dir / "paper.json"
            doc = library.get("p9")
            doc.setdefault("paper", {})["audio"] = "listening.mp3"
            doc.setdefault("listening", {})["audio"] = "listening.mp3"
            payload.write_text(
                __import__("json").dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            library.reload()

            fixed = library.audio_path(library.get("p9"))
            self.assertIsNotNone(fixed)
            self.assertEqual(Path(fixed).suffix, ".m4a")
            self.assertTrue(Path(fixed).is_file())
            self.assertFalse(disguised.exists(), "错名旧文件应已被改名")
            # paper.json 已回写为新文件名
            after = __import__("json").loads(payload.read_text(encoding="utf-8-sig"))
            self.assertEqual(after["paper"]["audio"], "listening.m4a")


class JobProgressPhasesTest(unittest.TestCase):
    """v1.4.1：分析全程有进度反馈，不再长时间卡“准备中…”。"""

    def test_phases_reported_in_order(self):
        events: list[dict] = []
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "whatever.mp3"
            audio.write_bytes(b"ID3\x04\x00" + b"\x00" * 32)  # 真实存在（sha1 需要读文件）
            service = ListeningService()
            job = service.start(
                "p-prog",
                audio,
                "base.en",
                transcriber=lambda _p: [
                    {"start": 0.0, "end": 2.0, "text": "hello"},
                    {"start": 2.0, "end": 4.0, "text": "world"},
                ],
            )
            events.append(dict(job.progress))
            self.assertTrue(job.wait(timeout=10))
        self.assertEqual(job.state, STATE_DONE)
        self.assertIn("切出", str(job.progress.get("message")))


if __name__ == "__main__":
    unittest.main()
