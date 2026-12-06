"""Audio side of the listening drill: model download, decoding and transcription.

Model weights are NOT shipped with the app. They are downloaded once from a
mirror into the user data directory and reused offline afterwards.

``faster_whisper.audio.decode_audio`` calls ``av.open(..., metadata_errors=...)``
which PyAV 19 removed, so decoding is done here with PyAV's current API and the
resulting 16 kHz mono float32 array is handed straight to ``WhisperModel``.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Sequence

from .store import default_data_dir

DEFAULT_ENDPOINT = "https://hf-mirror.com"
DEFAULT_MODEL = "small.en"

MODELS: dict[str, dict[str, Any]] = {
    "small.en": {
        "repo": "Systran/faster-whisper-small.en",
        "model_bin": 483_545_366,
        "approx_mb": 461,
    },
    "base.en": {
        "repo": "Systran/faster-whisper-base.en",
        "model_bin": 145_216_508,
        "approx_mb": 139,
    },
}

MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
MARKER_FILE = ".complete"
_CHUNK = 256 * 1024
_RETRIES = 3

ProgressCallback = Callable[[dict[str, Any]], None]


class ModelError(RuntimeError):
    """Raised when a model cannot be prepared or used."""


def models_root(data_dir: Path | None = None) -> Path:
    return Path(data_dir or default_data_dir()) / "models"


def model_dir(name: str, data_dir: Path | None = None) -> Path:
    if name not in MODELS:
        raise ModelError(f"未知的识别模型：{name}")
    return models_root(data_dir) / f"faster-whisper-{name}"


def model_ready(name: str, data_dir: Path | None = None) -> bool:
    try:
        target = model_dir(name, data_dir)
    except ModelError:
        return False
    marker = target / MARKER_FILE
    if not marker.is_file():
        return False
    for filename in MODEL_FILES:
        path = target / filename
        if not path.is_file() or path.stat().st_size == 0:
            return False
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    recorded = payload.get("files")
    if not isinstance(recorded, dict):
        return False
    for filename in MODEL_FILES:
        actual = (target / filename).stat().st_size
        if int(recorded.get(filename, -1) or -1) != actual:
            return False
    return True


def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _emit(callback: ProgressCallback | None, **payload: Any) -> None:
    if callback is not None:
        callback(payload)


def _cancelled(cancel: threading.Event | None) -> bool:
    return bool(cancel is not None and cancel.is_set())


def _download(
    url: str,
    destination: Path,
    on_progress: ProgressCallback | None,
    cancel: threading.Event | None,
    filename: str,
    expected_size: int | None,
) -> None:
    part = destination.with_suffix(destination.suffix + ".part")
    last_error: Exception | None = None
    for attempt in range(_RETRIES):
        if _cancelled(cancel):
            raise ModelError("cancelled")
        try:
            _download_once(url, part, on_progress, cancel, filename, expected_size)
            if expected_size is not None and part.stat().st_size != expected_size:
                raise ModelError(
                    f"{filename} 下载不完整（{part.stat().st_size}/{expected_size} 字节）"
                )
            part.replace(destination)
            return
        except ModelError:
            raise
        except Exception as exc:  # network hiccup: retry with resume
            last_error = exc
            time.sleep(1.5 * (attempt + 1))
    raise ModelError(f"下载 {filename} 失败：{last_error}")


def _download_once(
    url: str,
    part: Path,
    on_progress: ProgressCallback | None,
    cancel: threading.Event | None,
    filename: str,
    expected_size: int | None,
) -> None:
    offset = part.stat().st_size if part.exists() else 0
    if expected_size is not None and offset == expected_size:
        return
    request = urllib.request.Request(url, headers={"User-Agent": "CETGlassLab/1.0"})
    if offset:
        request.add_header("Range", f"bytes={offset}-")
    with urllib.request.urlopen(request, timeout=60) as response:
        total = expected_size
        if total is None:
            header = response.headers.get("Content-Length")
            total = offset + int(header) if header else 0
        mode = "ab" if offset and response.status == 206 else "wb"
        if mode == "wb":
            offset = 0
        done = offset
        with open(part, mode) as handle:
            while True:
                if _cancelled(cancel):
                    raise ModelError("cancelled")
                block = response.read(_CHUNK)
                if not block:
                    break
                handle.write(block)
                done += len(block)
                _emit(
                    on_progress,
                    phase="download",
                    file=filename,
                    done_bytes=done,
                    total_bytes=total or 0,
                    percent=round(done / total * 100, 1) if total else 0.0,
                )


def ensure_model(
    name: str,
    *,
    data_dir: Path | None = None,
    endpoint: str | None = None,
    on_progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> Path:
    """Make sure the model files exist locally, downloading them if needed."""
    target = model_dir(name, data_dir)
    if model_ready(name, data_dir):
        return target
    if _cancelled(cancel):
        raise ModelError("cancelled")
    target.mkdir(parents=True, exist_ok=True)
    base = (endpoint or os.getenv("CET_ASR_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")
    spec = MODELS[name]
    for filename in MODEL_FILES:
        if _cancelled(cancel):
            raise ModelError("cancelled")
        destination = target / filename
        expected = int(spec["model_bin"]) if filename == "model.bin" else None
        if destination.is_file() and destination.stat().st_size > 0:
            if expected is None or destination.stat().st_size == expected:
                continue
        url = f"{base}/{spec['repo']}/resolve/main/{filename}"
        _download(url, destination, on_progress, cancel, filename, expected)
    sizes = {filename: (target / filename).stat().st_size for filename in MODEL_FILES}
    if "model.bin" in sizes and sizes["model.bin"] != int(spec["model_bin"]):
        raise ModelError(
            f"模型文件大小不符：期望 {spec['model_bin']} 字节，实际 {sizes['model.bin']} 字节"
        )
    (target / MARKER_FILE).write_text(
        json.dumps({"name": name, "files": sizes}, ensure_ascii=False),
        encoding="utf-8",
    )
    return target


def decode_pcm(path: Path | str) -> Any:
    """Decode any container PyAV understands into 16 kHz mono float32 samples."""
    import av
    import numpy as np

    chunks: list[Any] = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise ModelError("音频文件里没有音频轨道")
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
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
        from faster_whisper import WhisperModel
    except Exception as exc:  # pragma: no cover - depends on optional install
        raise ModelError("未安装 faster-whisper，无法自动切分") from exc

    total = float(len(pcm)) / 16000.0 if hasattr(pcm, "__len__") else 0.0
    model = WhisperModel(str(model_path), device="cpu", compute_type="int8")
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
        _emit(
            on_progress,
            phase="transcribe",
            done_sec=float(segment.end),
            total_sec=total,
            percent=round(float(segment.end) / total * 100, 1) if total else 0.0,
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
    """Decode + transcribe one file. Returns duration and raw segments."""
    model_path = ensure_model(model_name, data_dir=data_dir, on_progress=on_progress, cancel=cancel)
    pcm = decode_pcm(path)
    _emit(on_progress, phase="decode", done_sec=len(pcm) / 16000.0, total_sec=len(pcm) / 16000.0, percent=0.0)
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
