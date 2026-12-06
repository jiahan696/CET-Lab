"""Dev tool: run the real listening split pipeline on a local audio file.

    python tools/check_split.py "E:\\path\\listening.mp3" --model base.en
    python tools/check_split.py "E:\\path\\listening.mp3" --paper-id cet6-2024-06-1

Prints every item with its bounds so the cue detection can be compared against
the real audio by hand. ``--paper-id`` additionally writes the result into that
paper's ``listening_segments.json``.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cetapp.listening_media import analyze_audio, ensure_model, sha1_file  # noqa: E402
from cetapp.listening_split import build_document, build_items, normalize_lines  # noqa: E402
from cetapp.paperlib import PaperLibrary  # noqa: E402
from cetapp.store import default_data_dir  # noqa: E402


def _clock(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 60:02d}:{total % 60:02d}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", type=Path)
    parser.add_argument("--model", default="base.en")
    parser.add_argument("--paper-id", default=None)
    args = parser.parse_args()

    if not args.audio.is_file():
        print(f"audio not found: {args.audio}")
        return 2

    data_dir = default_data_dir()
    started = time.time()
    print(f"[model] preparing {args.model} …", flush=True)

    def progress(payload: dict) -> None:
        if payload.get("phase") == "download":
            print(f"\r[model] {payload.get('file')} {payload.get('percent')}%", end="", flush=True)
        elif payload.get("phase") == "transcribe":
            print(f"\r[asr] {_clock(payload.get('done_sec', 0))} / {_clock(payload.get('total_sec', 0))}", end="", flush=True)

    ensure_model(args.model, data_dir=data_dir)
    print("\n[model] ready", flush=True)
    result = analyze_audio(args.audio, args.model, data_dir=data_dir, on_progress=progress)
    print(f"\n[asr] {result['duration_sec']:.1f}s audio in {time.time() - started:.1f}s", flush=True)

    items = build_items(normalize_lines(result["segments"]))
    print(f"\n[items] {len(items)}")
    for item in items:
        q = item.get("question_start")
        print(
            f"  {item['index']:>2}. {item['label']:<16} {_clock(item['start'])} – {_clock(item['end'])}"
            f"  ({item['kind']}, {item['end'] - item['start']:.0f}s, questions from "
            f"{_clock(float(q)) if q is not None else '—'})"
        )

    if args.paper_id:
        library = PaperLibrary(data_dir)
        paper = library.get(args.paper_id)
        if paper is None:
            print(f"[write] paper not found: {args.paper_id}")
            return 1
        document = build_document(
            paper_id=args.paper_id,
            audio=args.audio.name,
            audio_sha1=sha1_file(args.audio),
            duration_sec=result["duration_sec"],
            engine=result["engine"],
            items=items,
        )
        path = library.save_segments(paper, document)
        print(f"[write] {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
