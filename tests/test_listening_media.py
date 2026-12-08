from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from cetapp.listening_media import (
    DEFAULT_MODEL,
    MODELS,
    ModelError,
    bundled_files_ok,
    bundled_model_dir,
    decode_pcm,
    ensure_model,
    model_available,
    model_dir,
    model_ready,
    sha1_file,
    transcribe_segments,
)


class ModelPathTests(unittest.TestCase):
    def test_model_dir_lives_under_data_models(self) -> None:
        target = model_dir("base.en", Path("C:/data"))
        self.assertIn("models", str(target).lower())
        self.assertIn("base.en", target.name)

    def test_unknown_model_is_rejected(self) -> None:
        with self.assertRaises(ModelError):
            model_dir("huge.en", Path("C:/data"))

    def test_only_bundled_base_en_is_offered(self) -> None:
        # v1.2.6 政策：唯一模型 base.en，随安装包内置，不存在任何需下载的模型
        self.assertEqual(DEFAULT_MODEL, "base.en")
        self.assertEqual(list(MODELS), ["base.en"])

    def test_bundled_base_en_ships_with_repo(self) -> None:
        self.assertIsNotNone(bundled_model_dir("base.en"))
        self.assertTrue(bundled_files_ok("base.en"))

    def test_marker_without_sizes_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = model_dir("base.en", Path(tmp))
            target.mkdir(parents=True)
            for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
                (target / name).write_bytes(b"x")
            (target / ".complete").write_text("{}", encoding="utf-8")
            self.assertFalse(model_ready("base.en", data_dir=Path(tmp)))

    def test_model_ready_false_for_empty_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(model_ready("base.en", data_dir=Path(tmp)))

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
            with mock.patch.dict(MODELS, {"base.en": {"model_bin": 8, "approx_mb": 139}}):
                self.assertTrue(model_ready("base.en", data_dir=Path(tmp)))
                # 文件被截断（半截下载）就不算就绪
                (target / "model.bin").write_bytes(b"x")
                self.assertFalse(model_ready("base.en", data_dir=Path(tmp)))

    def test_legacy_marker_is_accepted(self) -> None:
        # 旧格式标记（{"model_bin": ...}，早期预置缓存）同样有效：
        # v1.2.6 修复"明明有模型仍被要求下载"的误判
        with tempfile.TemporaryDirectory() as tmp:
            target = model_dir("base.en", Path(tmp))
            target.mkdir(parents=True)
            for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
                (target / name).write_bytes(b"x" * 8)
            size = (target / "model.bin").stat().st_size
            (target / ".complete").write_text(
                json.dumps({"name": "base.en", "model_bin": size}), encoding="utf-8"
            )
            with mock.patch.dict(MODELS, {"base.en": {"model_bin": 8, "approx_mb": 139}}):
                self.assertTrue(model_ready("base.en", data_dir=Path(tmp)))
                # 但字节数对不上仍然拒绝
                (target / ".complete").write_text(
                    json.dumps({"name": "base.en", "model_bin": size + 1}), encoding="utf-8"
                )
                self.assertFalse(model_ready("base.en", data_dir=Path(tmp)))

    def test_ensure_model_cancelled_before_start(self) -> None:
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(ModelError):
                ensure_model("base.en", data_dir=Path(tmp), cancel=cancel)

    def test_ensure_model_uses_bundled_copy(self) -> None:
        # 空数据目录（= 新装机）：必须直接用内置模型，结果路径即内置目录
        with tempfile.TemporaryDirectory() as tmp:
            got = ensure_model("base.en", data_dir=Path(tmp))
        self.assertEqual(got, bundled_model_dir("base.en"))

    def test_ensure_model_never_downloads(self) -> None:
        # 模型既不在缓存也不随包：必须报错，且不存在任何被调用的下载入口
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("cetapp.listening_media.bundled_files_ok", return_value=False):
                with self.assertRaises(ModelError) as ctx:
                    ensure_model("base.en", data_dir=Path(tmp))
        self.assertIn("重新安装", str(ctx.exception))

    def test_model_available_via_bundled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(model_available("base.en", Path(tmp)))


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
