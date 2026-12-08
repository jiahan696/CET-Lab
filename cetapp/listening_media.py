"""Audio side of the listening drill: bundled model, decoding and transcription.

v1.2.6：识别模型 faster-whisper-base.en 随安装包内置（Setup 装入
``{app}\\models\\faster-whisper-base.en``；dist 免安装版同目录自带 ``models\\``）。
本模块**不含任何联网下载路径**——模型解析顺序 = 本机缓存 → 内置副本，
两者皆缺直接报错并提示重装，任何情况下都不会发起下载。

``faster_whisper.audio.decode_audio`` calls ``av.open(..., metadata_errors=...)``
which PyAV 19 removed, so decoding is done here with PyAV's current API and the
resulting 16 kHz mono float32 array is handed straight to ``WhisperModel``.
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from .store import default_data_dir

# 唯一识别模型：base.en，随安装包内置，开箱即用（不含需下载的可选模型）。
DEFAULT_MODEL = "base.en"

MODELS: dict[str, dict[str, Any]] = {
    "base.en": {
        "model_bin": 145_216_508,
        "approx_mb": 139,
    },
}

MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
MARKER_FILE = ".complete"

ProgressCallback = Callable[[dict[str, Any]], None]


class ModelError(RuntimeError):
    """Raised when a model cannot be prepared or used."""


def models_root(data_dir: Path | None = None) -> Path:
    return Path(data_dir or default_data_dir()) / "models"


def model_dir(name: str, data_dir: Path | None = None) -> Path:
    if name not in MODELS:
        raise ModelError(f"未知的识别模型：{name}")
    return models_root(data_dir) / f"faster-whisper-{name}"


def bundled_model_dir(name: str = DEFAULT_MODEL) -> Path | None:
    """随包内置模型目录：打包后 = exe 同级 ``models/``；开发态 = 仓库 ``models/``。"""
    if name not in MODELS:
        return None
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
    else:
        root = Path(__file__).resolve().parents[1]
    return root / "models" / f"faster-whisper-{name}"


def _files_ok(directory: Path, name: str) -> bool:
    for filename in MODEL_FILES:
        path = directory / filename
        if not path.is_file() or path.stat().st_size == 0:
            return False
    return (directory / "model.bin").stat().st_size == int(MODELS[name]["model_bin"])


def bundled_files_ok(name: str) -> bool:
    """内置模型文件是否齐全且 model.bin 字节数精确匹配。"""
    d = bundled_model_dir(name)
    return d is not None and _files_ok(d, name)


def model_ready(name: str, data_dir: Path | None = None) -> bool:
    try:
        target = model_dir(name, data_dir)
    except ModelError:
        return False
    marker = target / MARKER_FILE
    if not marker.is_file():
        return False
    if not _files_ok(target, name):
        return False
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    recorded = payload.get("files")
    if not isinstance(recorded, dict):
        # 旧格式标记（早期预置缓存用 {"model_bin": ...} 写入）同样视为有效：
        # 文件齐全且字节数匹配即可，不能因标记格式升级把历史缓存误判为失效
        # （否则明明有模型还会向用户索要"下载"，这正是 v1.2.6 修复的问题）。
        legacy = payload.get("model_bin")
        if legacy is None:
            return False
        return int(legacy) == (target / "model.bin").stat().st_size
    for filename in MODEL_FILES:
        actual = (target / filename).stat().st_size
        if int(recorded.get(filename, -1) or -1) != actual:
            return False
    return True


def model_available(name: str, data_dir: Path | None = None) -> bool:
    """本机缓存或随包内置任一可用即视为就绪。"""
    return model_ready(name, data_dir) or bundled_files_ok(name)


def _cancelled(cancel: threading.Event | None) -> bool:
    return bool(cancel is not None and cancel.is_set())


def detect_audio_suffix(path: Path | str, *, read_bytes: int = 16) -> str:
    """按文件头 magic bytes 识别真实音频格式，返回正确后缀（含点）。

    v1.4.1：修复"文件后缀与真实格式不符"导致的播放失败 —— 网络下载的
    听力文件常见实为 M4A 却叫 .mp3；Media Foundation 按扩展名创建
    mediasink，错配时报"激活创建 mediasink 失败"。识别不了的回退原后缀。
    """
    source = Path(path)
    fallback = source.suffix.lower() or ".mp3"
    try:
        with open(source, "rb") as fh:
            head = fh.read(read_bytes)
    except OSError:
        return fallback
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return ".m4a"  # ISO base media（含 M4A / MP4 音轨）
    if head[:3] == b"ID3":
        return ".mp3"
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return ".mp3"  # MPEG 帧同步
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:4] == b"fLaC":
        return ".flac"
    return fallback


# v1.4.1：WhisperModel 模块级缓存——首次加载约需 10-60 秒（139MB int8 量化），
# 缓存后重复分析秒级进入转写；RLock 兼顾缓存写入与转写互斥（WhisperModel
# 非并发安全，多任务串行化也避免 CPU 争抢）。
_MODEL_CACHE: dict[str, Any] = {}
_MODEL_LOCK = threading.RLock()


def load_whisper_model(model_path: Path | str, *, on_progress: ProgressCallback | None = None) -> Any:
    """加载/复用 WhisperModel（线程安全，v1.4.1 新增）。"""
    key = str(Path(model_path).resolve())
    with _MODEL_LOCK:
        model = _MODEL_CACHE.get(key)
        if model is None:
            if on_progress is not None:
                on_progress(
                    {
                        "phase": "model",
                        "message": "首次加载识别模型（约 10-60 秒，之后不再重复加载）…",
                    }
                )
            from faster_whisper import WhisperModel

            model = WhisperModel(str(model_path), device="cpu", compute_type="int8")
            _MODEL_CACHE[key] = model
            if on_progress is not None:
                on_progress({"phase": "model", "message": "模型就绪，开始转写…"})
        return model


def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def ensure_model(
    name: str,
    *,
    data_dir: Path | None = None,
    on_progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> Path:
    """返回可用模型目录：本机缓存 → 随包内置；两者皆缺立即报错。

    本函数不联网：历史上存在的下载分支已整体移除（v1.2.6）。
    """
    if _cancelled(cancel):
        raise ModelError("cancelled")
    if name not in MODELS:
        raise ModelError(f"未知的识别模型：{name}")
    target = model_dir(name, data_dir)
    if model_ready(name, data_dir):
        return target
    if bundled_files_ok(name):
        return bundled_model_dir(name)
    raise ModelError(
        f"识别模型 {name} 文件缺失：模型已随安装包内置"
        f"（models\\faster-whisper-{name}），若丢失请重新安装 CET-Lab 即可恢复；"
        "本应用不联网下载任何文件。"
    )


def decode_pcm(
    path: Path | str,
    *,
    on_progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> Any:
    """Decode any container PyAV understands into 16 kHz mono float32 samples.

    v1.4.1: 解码不再是无反馈黑盒 —— 按容器时长估算百分比，长音频可见进度。
    """
    import av
    import numpy as np

    chunks: list[Any] = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise ModelError("音频文件里没有音频轨道")
        stream = container.streams.audio[0]
        try:
            total_sec = float(container.duration) / 1_000_000.0  # av 时长为微秒
        except Exception:
            total_sec = 0.0
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        done_sec = 0.0
        last_report = -1.0
        for frame in container.decode(stream):
            if _cancelled(cancel):
                raise ModelError("cancelled")
            for out in resampler.resample(frame):
                samples = out.to_ndarray().reshape(-1)
                chunks.append(samples)
                done_sec += len(samples) / 16000.0
            if on_progress is not None and total_sec > 0 and done_sec - last_report >= 2.0:
                last_report = done_sec
                on_progress(
                    {
                        "phase": "decode",
                        "percent": round(min(100.0, done_sec / total_sec * 100.0), 1),
                        "message": f"解码音频… {min(100, int(done_sec / total_sec * 100))}%",
                    }
                )
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        raise ModelError("无法解码音频内容")
    pcm = np.concatenate(chunks).astype("float32") / 32768.0
    return pcm


def transcribe_segments(
    pcm: Any,
    model_path: Path | str,
    *,
    language: str = "en",
    on_progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> list[dict[str, Any]]:
    """Run faster-whisper on decoded PCM and return timestamped segments."""
    model_path = Path(model_path)
    if not (model_path / "model.bin").is_file():
        raise ModelError(f"模型文件不完整：{model_path}")
    if _cancelled(cancel):
        raise ModelError("cancelled")
    try:
        import faster_whisper  # noqa: F401 - 仅验证可用性，实加载在 load_whisper_model
    except Exception as exc:  # pragma: no cover - depends on optional install
        raise ModelError("未安装 faster-whisper，无法自动切分") from exc

    total = float(len(pcm)) / 16000.0 if hasattr(pcm, "__len__") else 0.0
    if on_progress is not None:
        on_progress(
            {
                "phase": "vad",
                "message": "首次转写前静音检测（可能需要十几秒，请耐心等待）…",
            }
        )
    with _MODEL_LOCK:  # v1.4.1：WhisperModel 非并发安全，串行化转写
        model = load_whisper_model(model_path, on_progress=on_progress)
        if _cancelled(cancel):
            raise ModelError("cancelled")
        segments, _info = model.transcribe(
            pcm,
            language=language,
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        collected: list[dict[str, Any]] = []
        for segment in segments:
            if _cancelled(cancel):
                raise ModelError("cancelled")
            text = (segment.text or "").strip()
            if text:
                collected.append({"start": float(segment.start), "end": float(segment.end), "text": text})
            if on_progress is not None:
                on_progress(
                    {
                        "phase": "transcribe",
                        "done_sec": float(segment.end),
                        "total_sec": total,
                        "percent": round(float(segment.end) / total * 100, 1) if total else 0.0,
                    }
                )
    return collected


def analyze_audio(
    path: Path | str,
    model_name: str,
    *,
    data_dir: Path | None = None,
    on_progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """Decode + transcribe one file. Returns duration and raw segments.

    v1.4.1：每个阶段都上报进度（检查模型 → 解码(带百分比) → 模型加载 →
    转写→ 完成），不再出现长时间停留“准备中…”的盲区。
    """
    if on_progress is not None:
        on_progress({"phase": "prepare", "message": "检查识别模型…"})
    model_path = ensure_model(model_name, data_dir=data_dir, on_progress=on_progress, cancel=cancel)
    pcm = decode_pcm(path, on_progress=on_progress, cancel=cancel)
    if on_progress is not None and len(pcm):
        on_progress(
            {
                "phase": "decode",
                "done_sec": len(pcm) / 16000.0,
                "total_sec": len(pcm) / 16000.0,
                "percent": 100.0,
            }
        )
    segments = transcribe_segments(pcm, model_path, on_progress=on_progress, cancel=cancel)
    return {
        "duration_sec": len(pcm) / 16000.0,
        "segments": segments,
        "engine": {
            "name": "faster-whisper",
            "model": model_name,
            "compute_type": "int8",
            "language": "en",
        },
    }
