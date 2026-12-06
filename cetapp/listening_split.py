"""Pure segmentation logic for listening audio.

Turns transcript lines (``start`` / ``end`` / ``text``) into drill items such as
``Conversation 1`` or ``Passage 2``. No IO, no model, no flet: everything here is
a pure function so it can be unit tested and reused by the view.

Item model::

    {
        "id": "itm-1",
        "index": 1,
        "label": "Conversation 1",
        "kind": "conversation",
        "start": 35.1,
        "end": 223.0,
        "question_start": 147.0,   # None when the audio has no question block
        "question_end": 223.0,
        "source": "auto",
        "lines": [{"start": ..., "end": ..., "text": ..., "role": ...}],
    }
"""
from __future__ import annotations

import re
from typing import Any, Iterable

SCHEMA = "cet-glass-listening/v1"

MIN_ITEM_SEC = 20.0
GAP_SEC = 2.0
MAX_ITEM_SEC = 420.0
QUESTION_TOLERANCE_SEC = 0.15
SET_BOUND_MIN_SEC = 1.0

_WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_KIND_LABEL = {
    "conversation": "Conversation",
    "dialogue": "Dialogue",
    "passage": "Passage",
    "lecture": "Lecture",
    "talk": "Talk",
    "recording": "Recording",
    "report": "Report",
    "interview": "Interview",
    "story": "Story",
}

_KIND_PATTERNS = {
    "conversation": r"conversations?",
    "dialogue": r"dialogues?",
    "passage": r"passages?",
    "lecture": r"lectures?",
    "talk": r"talks?",
    "recording": r"recordings?",
    "report": r"(?:news\s+)?reports?",
    "interview": r"interviews?",
    "story": r"stor(?:y|ies)",
}

_ITEM_CUE_RE = re.compile(
    r"^(?P<kind>"
    + "|".join(_KIND_PATTERNS.values())
    + r")\b[\s:.,\-]*(?P<num>\d{1,2}|"
    + "|".join(_WORD_NUMBERS)
    + r")?\b",
    re.IGNORECASE,
)

_SECTION_RE = re.compile(r"^(?:section\s+[a-c]\b|part\s+(?:one|two|three|four|i{1,3}|iv|v)\b)", re.IGNORECASE)
_DIRECTIONS_RE = re.compile(
    r"^(?:directions?\b|in this section\b|now you will hear\b|after you hear\b|"
    r"both the (?:conversation|passage) and the questions\b)",
    re.IGNORECASE,
)
_QUESTION_BLOCK_RE = re.compile(
    r"^questions?\s+\d{1,2}\s*(?:-|–|—|to|through|and)\s*\d{1,2}\b",
    re.IGNORECASE,
)
_SINGLE_QUESTION_RE = re.compile(r"^questions?\s+\d{1,2}\b[.:]?", re.IGNORECASE)


# --------------------------------------------------------------------------- cues


def _canonical_kind(raw: str) -> str:
    lowered = raw.lower()
    for kind, pattern in _KIND_PATTERNS.items():
        if re.fullmatch(pattern, lowered, re.IGNORECASE):
            return kind
    return "unknown"


def _number(value: str | None) -> int | None:
    if not value:
        return None
    if value.isdigit():
        return int(value)
    return _WORD_NUMBERS.get(value.lower())


def cue_of(text: str) -> tuple[str, str] | None:
    """Return ``(kind, label)`` when ``text`` announces a listening item."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    match = _ITEM_CUE_RE.match(cleaned)
    if not match:
        return None
    number = _number(match.group("num"))
    if number is None:
        # A bare kind ("Passage.") counts only when nothing else follows;
        # otherwise ordinary speech such as "Interview went well." would split.
        rest = cleaned[match.end() :].strip(" .,:;-")
        if rest:
            return None
        number = 0
    kind = _canonical_kind(match.group("kind"))
    if kind == "unknown":
        return None
    label = f"{_KIND_LABEL[kind]} {number}" if number else _KIND_LABEL[kind]
    return kind, label


def is_question_cue(text: str) -> bool:
    cleaned = (text or "").strip()
    return bool(_QUESTION_BLOCK_RE.match(cleaned) or _SINGLE_QUESTION_RE.match(cleaned))


def _is_question_block(text: str) -> bool:
    return bool(_QUESTION_BLOCK_RE.match((text or "").strip()))


def classify_role(text: str) -> str:
    """``narration`` / ``question`` / ``speech``."""
    cleaned = (text or "").strip()
    if not cleaned:
        return "speech"
    if _SECTION_RE.match(cleaned) or _DIRECTIONS_RE.match(cleaned):
        return "narration"
    if cue_of(cleaned):
        return "narration"
    if _QUESTION_BLOCK_RE.match(cleaned):
        return "narration"
    if _SINGLE_QUESTION_RE.match(cleaned):
        return "question"
    return "speech"


# ------------------------------------------------------------------------- lines


def normalize_lines(raw: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Clean transcript lines, drop empties, attach roles, sort by time."""
    lines: list[dict[str, Any]] = []
    for entry in raw:
        text = str(entry.get("text", "")).replace(">>", " ").strip()
        text = re.sub(r"\s+", " ", text)
        if not text or not re.search(r"[A-Za-z\u4e00-\u9fff]", text):
            continue
        try:
            start = float(entry.get("start", 0.0) or 0.0)
            end = float(entry.get("end", 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        lines.append(
            {"start": round(start, 3), "end": round(end, 3), "text": text, "role": classify_role(text)}
        )
    lines.sort(key=lambda line: (line["start"], line["end"]))
    return lines


# ------------------------------------------------------------------------- items


def _slice_lines(lines: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    return [line for line in lines if line["start"] >= start - 0.001 and line["start"] < end - 0.001]


def _question_range(lines: list[dict[str, Any]], item_end: float) -> tuple[float | None, float | None]:
    for line in lines:
        if _is_question_block(line["text"]):
            return line["start"], item_end
    for line in lines:
        if _SINGLE_QUESTION_RE.match(line["text"]):
            return line["start"], item_end
    return None, None


def _make_item(
    lines: list[dict[str, Any]],
    start: float,
    end: float,
    *,
    kind: str,
    label: str,
) -> dict[str, Any]:
    body = _slice_lines(lines, start, end)
    question_start, question_end = _question_range(body, end)
    return {
        "id": "",
        "index": 0,
        "label": label,
        "kind": kind,
        "start": round(start, 3),
        "end": round(end, 3),
        "question_start": round(question_start, 3) if question_start is not None else None,
        "question_end": round(question_end, 3) if question_end is not None else None,
        "source": "auto",
        "lines": body,
    }


def _from_cues(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cues: list[tuple[int, str, str]] = []
    for position, line in enumerate(lines):
        found = cue_of(line["text"])
        if found:
            cues.append((position, found[0], found[1]))
    items: list[dict[str, Any]] = []
    for order, (position, kind, label) in enumerate(cues):
        start = lines[position]["start"]
        if order + 1 < len(cues):
            end = lines[cues[order + 1][0]]["start"]
        else:
            end = lines[-1]["end"]
        if end <= start:
            continue
        items.append(_make_item(lines, start, end, kind=kind, label=label))
    return items


def _from_gaps(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    bucket: list[dict[str, Any]] = []
    for line in lines:
        if bucket and line["start"] - bucket[-1]["end"] >= GAP_SEC and bucket[-1]["end"] - bucket[0]["start"] >= MIN_ITEM_SEC:
            items.append(_make_item(lines, bucket[0]["start"], bucket[-1]["end"], kind="unknown", label=""))
            bucket = []
        bucket.append(line)
    if bucket:
        items.append(_make_item(lines, bucket[0]["start"], bucket[-1]["end"], kind="unknown", label=""))
    return items


def _merge_pair(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    merged = dict(first)
    merged["end"] = max(first["end"], second["end"])
    merged["lines"] = sorted(first["lines"] + second["lines"], key=lambda line: line["start"])
    question_start = first.get("question_start") or second.get("question_start")
    merged["question_start"] = question_start
    merged["question_end"] = merged["end"] if question_start is not None else None
    return merged


def _enforce_min(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = list(items)
    changed = True
    while changed and len(result) > 1:
        changed = False
        for position, item in enumerate(result):
            if item["end"] - item["start"] >= MIN_ITEM_SEC:
                continue
            if position > 0:
                result[position - 1 : position + 1] = [_merge_pair(result[position - 1], item)]
            else:
                result[0:2] = [_merge_pair(item, result[1])]
            changed = True
            break
    return result


def _largest_gap(lines: list[dict[str, Any]]) -> float | None:
    best: tuple[float, float] | None = None
    for previous, current in zip(lines, lines[1:]):
        gap = current["start"] - previous["end"]
        if best is None or gap > best[1] - best[0]:
            best = (previous["end"], current["start"])
    if best is None or best[1] <= best[0]:
        return None
    return best[1]


def _enforce_max(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in items:
        queue = [item]
        while queue:
            current = queue.pop(0)
            if current["end"] - current["start"] <= MAX_ITEM_SEC:
                result.append(current)
                continue
            cut = _largest_gap(current["lines"])
            if cut is None or not (current["start"] < cut < current["end"]):
                # No silence to cut on: fall back to the midpoint so an over-long
                # item still becomes drillable chunks.
                cut = round((current["start"] + current["end"]) / 2, 3)
            left = _make_item(
                current["lines"], current["start"], cut, kind=current["kind"], label=current["label"]
            )
            right = _make_item(
                current["lines"], cut, current["end"], kind=current["kind"], label=current["label"]
            )
            queue.extend([left, right])
    return result


def _label_counters(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counters: dict[str, int] = {}
    used: set[str] = set()
    for item in items:
        kind = item["kind"]
        label = item.get("label") or ""
        explicit = 0
        if label:
            match = re.search(r"(\d+)$", label)
            explicit = int(match.group(1)) if match else 0
            counters[kind] = max(counters.get(kind, 0), explicit)
        if not label or label in used:
            counters[kind] = counters.get(kind, 0) + 1
            label = f"{_KIND_LABEL.get(kind, 'Segment')} {counters[kind]}"
        item["label"] = label
        used.add(label)
    return items


def reindex(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Assign stable ids and sequential ``index`` values."""
    for position, item in enumerate(items, start=1):
        item["id"] = f"itm-{position}"
        item["index"] = position
    return items


def build_items(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group transcript lines into drill items."""
    if not lines:
        return []
    if not any(line["role"] in {"speech", "question"} for line in lines):
        return []
    cues = [line for line in lines if cue_of(line["text"])]
    items = _from_cues(lines) if cues else _from_gaps(lines)
    items = _enforce_min(items)
    items = _enforce_max(items)
    items.sort(key=lambda entry: (entry["start"], entry["end"]))
    items = _label_counters(items)
    return reindex(items)


# -------------------------------------------------------------------- edit tools


def _copy(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(item, lines=list(item.get("lines", []))) for item in items]


def merge_with_next(items: list[dict[str, Any]], index: int) -> list[dict[str, Any]]:
    result = _copy(items)
    if not 0 <= index < len(result) - 1:
        return result
    result[index : index + 2] = [_merge_pair(result[index], result[index + 1])]
    return reindex(result)


def split_item_at(items: list[dict[str, Any]], index: int, at: float) -> list[dict[str, Any]] | None:
    if not 0 <= index < len(items):
        return None
    item = items[index]
    if not (item["start"] + 0.5 < at < item["end"] - 0.5):
        return None
    result = _copy(items)
    first = dict(item, lines=[], end=round(at, 3))
    second = dict(item, lines=[], start=round(at, 3), label=f"{item['label']} · 2", source="manual")
    question_start = item.get("question_start")
    if question_start is not None and question_start < at:
        first["question_start"] = question_start
        first["question_end"] = first["end"]
        second["question_start"] = None
        second["question_end"] = None
    elif question_start is not None:
        first["question_start"] = None
        first["question_end"] = None
        second["question_start"] = question_start
        second["question_end"] = second["end"]
    first["lines"] = _slice_lines(item["lines"], first["start"], first["end"])
    second["lines"] = _slice_lines(item["lines"], second["start"], second["end"])
    result[index : index + 1] = [first, second]
    return reindex(result)


def rename_item(items: list[dict[str, Any]], index: int, label: str) -> list[dict[str, Any]]:
    result = _copy(items)
    if not 0 <= index < len(result):
        return result
    cleaned = (label or "").strip()
    if cleaned:
        result[index]["label"] = cleaned
    return result


def delete_item(items: list[dict[str, Any]], index: int) -> list[dict[str, Any]]:
    result = _copy(items)
    if not 0 <= index < len(result):
        return result
    del result[index]
    return reindex(result)


def set_start(items: list[dict[str, Any]], index: int, at: float) -> list[dict[str, Any]]:
    result = _copy(items)
    if not 0 <= index < len(result):
        return result
    item = result[index]
    lower = result[index - 1]["end"] if index > 0 else 0.0
    upper = item["end"] - SET_BOUND_MIN_SEC
    if upper <= lower:
        return result
    item["start"] = round(min(max(at, lower), upper), 3)
    question_start = item.get("question_start")
    if question_start is not None and question_start < item["start"]:
        item["question_start"] = None
        item["question_end"] = None
    item["lines"] = _slice_lines(item["lines"], item["start"], item["end"])
    item["source"] = "manual"
    return result


def set_end(items: list[dict[str, Any]], index: int, at: float) -> list[dict[str, Any]]:
    result = _copy(items)
    if not 0 <= index < len(result):
        return result
    item = result[index]
    upper = result[index + 1]["start"] if index + 1 < len(result) else at
    lower = item["start"] + SET_BOUND_MIN_SEC
    if upper <= lower:
        return result
    item["end"] = round(min(max(at, lower), upper), 3)
    question_start = item.get("question_start")
    if question_start is not None:
        if item["end"] <= float(question_start):
            item["question_start"] = None
            item["question_end"] = None
        else:
            item["question_end"] = item["end"]
    item["lines"] = _slice_lines(item["lines"], item["start"], item["end"])
    item["source"] = "manual"
    return result


def validate(items: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    previous_end = -1.0
    for position, item in enumerate(items):
        label = item.get("label") or f"#{position + 1}"
        start = float(item.get("start", 0.0))
        end = float(item.get("end", 0.0))
        if not item.get("label"):
            errors.append(f"{label}: label is empty")
        if end - start < SET_BOUND_MIN_SEC:
            errors.append(f"{label}: duration below {SET_BOUND_MIN_SEC}s")
        if start < previous_end - 0.05:
            errors.append(f"{label}: overlaps the previous item")
        question_start = item.get("question_start")
        if question_start is not None:
            if not (start <= float(question_start) <= end):
                errors.append(f"{label}: question_start outside the item")
            question_end = item.get("question_end")
            if question_end is not None and float(question_end) < float(question_start):
                errors.append(f"{label}: question_end before question_start")
        previous_end = max(previous_end, end)
    return errors


# ------------------------------------------------------------------- persistence


def build_document(
    paper_id: str,
    audio: str,
    audio_sha1: str,
    duration_sec: float,
    engine: dict[str, Any],
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "paper_id": paper_id,
        "audio": audio,
        "audio_sha1": audio_sha1,
        "duration_sec": round(float(duration_sec), 3),
        "engine": dict(engine),
        "created_at": "",
        "edited_at": None,
        "edited": False,
        "items": _copy(items),
    }


def items_from_document(document: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(document, dict):
        return []
    raw = document.get("items")
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        try:
            start = float(entry.get("start", 0.0))
            end = float(entry.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        lines = entry.get("lines") if isinstance(entry.get("lines"), list) else []
        items.append(
            {
                "id": str(entry.get("id", "")),
                "index": int(entry.get("index", len(items) + 1) or len(items) + 1),
                "label": str(entry.get("label", "")),
                "kind": str(entry.get("kind", "unknown")),
                "start": start,
                "end": end,
                "question_start": entry.get("question_start"),
                "question_end": entry.get("question_end"),
                "source": str(entry.get("source", "auto")),
                "lines": [line for line in lines if isinstance(line, dict)],
            }
        )
    return reindex(items)


def segments_stale(document: dict[str, Any] | None, audio_sha1: str, model: str) -> str | None:
    """Explain why cached items no longer match the audio/model, else None."""
    if not isinstance(document, dict):
        return None
    cached_sha1 = str(document.get("audio_sha1") or "")
    if cached_sha1 and audio_sha1 and cached_sha1 != audio_sha1:
        return "音频文件已更换，需要重新分析"
    engine = document.get("engine") or {}
    cached_model = str(engine.get("model") or "")
    if model and cached_model and cached_model != model:
        return f"切分由 {cached_model} 生成，当前模型是 {model}"
    return None


# ---------------------------------------------------------------------- playback


def playback_range(item: dict[str, Any], include_questions: bool) -> tuple[float, float]:
    start = float(item["start"])
    end = float(item["end"])
    question_start = item.get("question_start")
    if include_questions or question_start is None:
        return start, end
    return start, min(float(question_start), end)


def clamp_range(start: float, end: float, duration: float | None) -> tuple[float, float]:
    """Clamp a playback range into the real audio length."""
    begin = max(0.0, float(start))
    finish = float(end)
    if duration and duration > 0:
        limit = float(duration)
        if begin >= limit:
            begin = max(0.0, limit - 0.5)
        finish = min(finish, limit)
    if finish <= begin:
        finish = begin + 0.5
    return begin, finish


def playback_action(position: float, start: float, end: float, loop: bool) -> str:
    """Decide what the player should do at ``position`` (all values in seconds)."""
    if position >= end - QUESTION_TOLERANCE_SEC:
        return "restart" if loop else "stop"
    return "none"
