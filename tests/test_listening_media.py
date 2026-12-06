from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path

from cetapp.listening_media import (
    DEFAULT_MODEL,
    MODELS,
    ModelError,
    decode_pcm,
    ensure_model,
    model_dir,
    model_ready,
    sha1_file,
    transcribe_segments,
)


class ModelPathTests(unittest.TestCase):
    def test_model_dir_lives_under_data_models(self) -> None:
        target = model_dir("small.en", Path("C:/data"))
        self.assertIn("models", str(target).lower())
        self.assertIn("small.en", target.name)

    def test_unknown_model_is_rejected(self) -> None:
        with self.assertRaises(ModelError):
            model_dir("huge.en", Path("C:/data"))

    def test_marker_without_sizes_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = model_dir("small.en", Path(tmp))
            target.mkdir(parents=True)
            for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
                (target / name).write_bytes(b"x")
            (target / ".complete").write_text("{}", encoding="utf-8")
            self.assertFalse(model_ready("small.en", data_dir=Path(tmp)))

    def test_default_model_is_small_en(self) -> None:
        self.assertEqual(DEFAULT_MODEL, "small.en")
        self.assertIn("small.en", MODELS)
        self.assertIn("base.en", MODELS)

    def test_model_ready_false_for_empty_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(model_ready("small.en", data_dir=Path(tmp)))

    def test_model_ready_true_after_complete_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = model_dir("base.en", Path(tmp))
            target.mkdir(parents=True)
            sizes = {}
            for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
                (target / name).write_bytes(b"x" * 8)
                sizes[name] = 8
            (target / ".complete").write_text(
                json.dumps({"name": "base.en", "files": sizes}), encoding="utf-8"
            )
            self.assertTrue(model_ready("base.en", data_dir=Path(tmp)))
            # 文件被截断（半截下载）就不算就绪
            (target / "model.bin").write_bytes(b"x")
            self.assertFalse(model_ready("base.en", data_dir=Path(tmp)))
            (target / "model.bin").write_bytes(b"x" * 8)
            self.assertTrue(model_ready("base.en", data_dir=Path(tmp)))
            # 旧的标记格式不再被接受
            (target / ".complete").write_text(json.dumps({"model_bin": 1}), encoding="utf-8")
            self.assertFalse(model_ready("base.en", data_dir=Path(tmp)))

    def test_ensure_model_cancelled_before_start(self) -> None:
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(ModelError):
                ensure_model("base.en", data_dir=Path(tmp), cancel=cancel)


class HashingTests(unittest.TestCase):
    def test_sha1_of_known_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.bin"
            path.write_bytes(b"hello")
            self.assertEqual(sha1_file(path), "aaf4c61ddcc5e8a2dabede0f3b482cd9aea9434d")


class DecodeTests(unittest.TestCase):
    def test_decode_pcm_reads_wav_as_float32_mono_16k(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tone.wav"
            with wave.open(str(path), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(16000)
                handle.writeframes(b"\x00\x10" * 16000)  # 1 秒
            pcm = decode_pcm(path)
            self.assertEqual(pcm.ndim, 1)
            self.assertAlmostEqual(len(pcm) / 16000, 1.0, places=2)
            self.assertLessEqual(float(abs(pcm).max()), 1.0)


class TranscribeTests(unittest.TestCase):
    def test_transcribe_missing_model_raises_model_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ModelError):
                transcribe_segments(
                    [0.0] * 1600, Path(tmp) / "nope", language="en"
                )


if __name__ == "__main__":
    unittest.main()
