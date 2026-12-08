"""notes.py — TeleAgent 报告中心存储（报告桥的展示侧）。

技能（sjzu-cet-express）把试卷解析 / 错题归纳等 Markdown 报告写进
``<data_dir>/notes/<note_id>.json``，本模块负责列出、读取、删除；报告中心
视图（views/notes.py）直接渲染 ``markdown`` 字段。与 ai_bridge 一样是零网络
、零协议的文件桥，报告读的是活文件，不需要启动合并。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .utils import now_iso

NOTE_SCHEMA = "cet-teleagent-note/v1"
NOTES_DIR_NAME = "notes"

NOTE_KIND_LABELS = {
    "analysis": "试卷解析",
    "error": "错题归纳",
    "vocab": "词汇清单",
    "listening": "听力精听",
    "generic": "学习报告",
}


def notes_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / NOTES_DIR_NAME


def kind_label(kind: str) -> str:
    return NOTE_KIND_LABELS.get(str(kind or ""), "学习报告")


def normalize_note(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """校验并补全一份报告；非法结构返回 None（不中断列表）。"""
    if not isinstance(raw, dict) or raw.get("schema") != NOTE_SCHEMA:
        return None
    markdown = str(raw.get("markdown", "") or "").strip()
    if not markdown:
        return None
    note = dict(raw)
    note["id"] = str(raw.get("id", "") or "")
    note["kind"] = str(raw.get("kind", "") or "generic")
    note["title"] = str(raw.get("title", "") or "未命名报告")
    note["level"] = str(raw.get("level", "") or "")
    note["paper"] = raw.get("paper") if isinstance(raw.get("paper"), dict) else {}
    note["created_at"] = str(raw.get("created_at", "") or "")
    note["generated_by"] = str(raw.get("generated_by", "") or "")
    note["markdown"] = markdown
    return note


def list_notes(data_dir: Path | str) -> list[dict[str, Any]]:
    """全部报告，新→旧；坏文件跳过不抛异常。"""
    directory = notes_dir(data_dir)
    if not directory.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        note = normalize_note(raw)
        if note is None:
            continue
        note["_path"] = str(path)
        rows.append(note)
    rows.sort(key=lambda n: (n.get("created_at", ""), n.get("id", "")), reverse=True)
    return rows


def load_note(data_dir: Path | str, note_id: str) -> dict[str, Any] | None:
    for note in list_notes(data_dir):
        if note["id"] == note_id:
            return note
    return None


def save_note(
    data_dir: Path | str,
    *,
    kind: str,
    title: str,
    markdown: str,
    level: str = "",
    paper: dict[str, Any] | None = None,
    note_id: str = "",
    generated_by: str = "",
) -> dict[str, Any]:
    """技能桥写回入口（exe 内部一般不直接新增报告）。原子写，防半文件。"""
    markdown = (markdown or "").strip()
    if not markdown:
        raise ValueError("报告正文为空")
    note = {
        "schema": NOTE_SCHEMA,
        "id": note_id,
        "kind": kind,
        "title": title or "未命名报告",
        "level": level,
        "paper": paper or {},
        "created_at": now_iso(),
        "generated_by": generated_by or "TeleAgent · sjzu-cet-express",
        "markdown": markdown,
    }
    directory = notes_dir(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{note['id']}.json"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(note, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    note["_path"] = str(path)
    return note


def delete_note(data_dir: Path | str, note_id: str) -> bool:
    for note in list_notes(data_dir):
        if note["id"] != note_id:
            continue
        try:
            Path(note["_path"]).unlink(missing_ok=True)
        except OSError:
            return False
        return True
    return False


def note_stats(data_dir: Path | str) -> dict[str, Any]:
    notes = list_notes(data_dir)
    latest = notes[0].get("created_at", "") if notes else ""
    by_kind: dict[str, int] = {}
    for note in notes:
        by_kind[note["kind"]] = by_kind.get(note["kind"], 0) + 1
    return {"total": len(notes), "latest": latest, "by_kind": by_kind}
