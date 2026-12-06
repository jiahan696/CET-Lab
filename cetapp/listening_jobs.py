"""Background analysis job for the listening drill.

The job owns a worker thread so a long transcription survives page navigation.
The view polls ``job.state`` / ``job.progress`` instead of receiving callbacks
from the thread, which keeps all flet control updates on the UI loop.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from .listening_media import ModelError, analyze_audio, sha1_file
from .listening_split import build_document, build_items, normalize_lines

STATE_RUNNING = "running"
STATE_DONE = "done"
STATE_ERROR = "error"
STATE_CANCELLED = "cancelled"

Transcriber = Callable[[Any], list[dict[str, Any]]]


class ListeningJob:
    def __init__(self, paper_id: str, audio_path: Path, model_name: str) -> None:
        self.paper_id = paper_id
        self.audio_path = Path(audio_path)
        self.model_name = model_name
        self.state = STATE_RUNNING
        self.error: str | None = None
        self.document: dict[str, Any] | None = None
        self.progress: dict[str, Any] = {
            "phase": "queued",
            "percent": 0.0,
            "done_sec": 0.0,
            "total_sec": 0.0,
            "file": "",
            "message": "准备中…",
        }
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ helpers
    def update_progress(self, payload: dict[str, Any]) -> None:
        self.progress.update(payload)
        phase = payload.get("phase")
        if phase == "download":
            name = payload.get("file", "")
            self.progress["message"] = f"下载模型 {name} · {payload.get('percent', 0)}%"
        elif phase == "transcribe":
            done = float(payload.get("done_sec", 0.0) or 0.0)
            total = float(payload.get("total_sec", 0.0) or 0.0)
            self.progress["message"] = f"转写中 {_clock(done)} / {_clock(total)}"
        elif phase == "decode":
            self.progress["message"] = "解码音频…"

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float | None = None) -> bool:
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def run(self, transcriber: Transcriber | None = None, data_dir: Path | None = None) -> None:
        """Worker body. Runs in its own thread; never raises."""
        try:
            if transcriber is None:
                result = analyze_audio(
                    self.audio_path,
                    self.model_name,
                    data_dir=data_dir,
                    on_progress=self.update_progress,
                    cancel=self._cancel,
                )
            else:
                segments = transcriber(self.audio_path)
                duration = float(segments[-1]["end"]) if segments else 0.0
                result = {
                    "duration_sec": duration,
                    "segments": segments,
                    "engine": {
                        "name": "faster-whisper",
                        "model": self.model_name,
                        "compute_type": "int8",
                        "language": "en",
                    },
                }
            if self.cancelled:
                self.state = STATE_CANCELLED
                return
            items = build_items(normalize_lines(result["segments"]))
            self.progress["percent"] = 100.0
            self.progress["message"] = f"切出 {len(items)} 段"
            self.document = build_document(
                paper_id=self.paper_id,
                audio=self.audio_path.name,
                audio_sha1=sha1_file(self.audio_path),
                duration_sec=float(result["duration_sec"]),
                engine=dict(result["engine"]),
                items=items,
            )
            self.state = STATE_DONE
        except ModelError as exc:
            cancelled = str(exc) == "cancelled"
            self.state = STATE_CANCELLED if cancelled else STATE_ERROR
            self.error = None if cancelled else str(exc)
        except Exception as exc:  # pragma: no cover - defensive
            self.state = STATE_ERROR
            self.error = f"{type(exc).__name__}: {exc}"


class ListeningService:
    """Keeps at most one job per paper, alive across page navigation."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir
        self._jobs: dict[str, ListeningJob] = {}

    def job(self, paper_id: str) -> ListeningJob | None:
        return self._jobs.get(paper_id)

    def running(self, paper_id: str) -> bool:
        job = self._jobs.get(paper_id)
        return job is not None and job.state == STATE_RUNNING

    def start(
        self,
        paper_id: str,
        audio_path: Path,
        model_name: str,
        *,
        transcriber: Transcriber | None = None,
    ) -> ListeningJob:
        current = self._jobs.get(paper_id)
        if current is not None and current.state == STATE_RUNNING:
            return current
        job = ListeningJob(paper_id, Path(audio_path), model_name)
        self._jobs[paper_id] = job
        thread = threading.Thread(
            target=job.run,
            kwargs={"transcriber": transcriber, "data_dir": self.data_dir},
            daemon=True,
            name=f"listening-{paper_id}",
        )
        job._thread = thread
        try:
            thread.start()
        except Exception as exc:  # pragma: no cover - OS level failure
            job.state = STATE_ERROR
            job.error = f"无法启动分析线程：{exc}"
            self._jobs.pop(paper_id, None)
        return job

    def cancel(self, paper_id: str) -> None:
        job = self._jobs.get(paper_id)
        if job is not None:
            job.cancel()

    def forget(self, paper_id: str) -> None:
        """Drop a finished job so the next start begins clean."""
        job = self._jobs.get(paper_id)
        if job is None or job.state == STATE_RUNNING:
            return
        self._jobs.pop(paper_id, None)


def _clock(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"
