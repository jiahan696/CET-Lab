"""recycle.py — 回收站（v1.3.0）：删除只做初步删除，清空/彻底删除才落地。

设计：
* 四类内容支持软删除：错题（wrong）、单词（word）、导入试卷（paper）、
  学习报告（note）。
* 轻量内容（错题/单词/试卷）把完整条目快照存进
  ``<data_dir>/recycle_bin.json``；试卷的 JSON/音频文件原地保留，仅通过
  ``paperlib`` 的回收站过滤器从列表里隐藏，彻底删除时才物理删除文件。
* 报告（note）是活文件：软删除=把 ``notes/<id>.json`` 移入
  ``<data_dir>/recycle_notes/``；恢复=移回；彻底删除=删文件。
* ``enabled=False`` 时 ``soft_*`` 返回 ``"off"``，由调用方走原来的直接
  删除路径（保留 v1.2.x 及之前的行为）。
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any

from .notes import notes_dir
from .utils import now_iso

BIN_FILENAME = "recycle_bin.json"
NOTE_TRASH_DIRNAME = "recycle_notes"

KIND_LABELS = {
    "wrong": "错题",
    "word": "单词",
    "paper": "试卷",
    "note": "报告",
}

_lock = threading.RLock()


def bin_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / BIN_FILENAME


def note_trash_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / NOTE_TRASH_DIRNAME


def _load(data_dir: Path | str) -> list[dict[str, Any]]:
    path = bin_path(data_dir)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, dict):
        return []
    items = raw.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _save(data_dir: Path | str, items: list[dict[str, Any]]) -> None:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    payload = {"schema": "cet-recycle-bin/v1", "updated_at": now_iso(), "items": items}
    tmp = bin_path(data_dir).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, bin_path(data_dir))


def items(data_dir: Path | str, *, kind: str | None = None) -> list[dict[str, Any]]:
    rows = [i for i in _load(data_dir) if not kind or i.get("kind") == kind]
    return sorted(rows, key=lambda i: i.get("deleted_at", ""), reverse=True)


def count(data_dir: Path | str, *, kind: str | None = None) -> int:
    return len(items(data_dir, kind=kind))


def has(data_dir: Path | str, kind: str, item_id: str) -> bool:
    return any(
        i.get("kind") == kind and i.get("id") == item_id for i in _load(data_dir)
    )


# ------------------------------------------------------------------ put
def put(
    data_dir: Path | str,
    *,
    kind: str,
    item_id: str,
    title: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """放入回收站；同名同 id 条目会被覆盖（保留最新快照）。"""
    with _lock:
        existing = _load(data_dir)
        existing = [i for i in existing if not (i.get("kind") == kind and i.get("id") == item_id)]
        entry = {
            "kind": kind,
            "id": item_id,
            "title": title or item_id,
            "deleted_at": now_iso(),
            "payload": payload or {},
        }
        existing.append(entry)
        _save(data_dir, existing)
        return entry


# --------------------------------------------------------- note file ops
def put_note_file(data_dir: Path | str, note: dict[str, Any]) -> Path | None:
    """把报告文件从 notes/ 移入 recycle_notes/，返回新路径。"""
    src = Path(note.get("_path") or (notes_dir(data_dir) / f"{note.get('id','')}.json"))
    if not src.is_file():
        return None
    trash = note_trash_dir(data_dir)
    trash.mkdir(parents=True, exist_ok=True)
    dst = trash / src.name
    try:
        shutil.move(str(src), str(dst))
    except OSError:
        return None
    return dst


def note_from_trash(data_dir: Path | str, note_id: str) -> Path | None:
    """报告在回收站目录里的文件路径（若存在）。"""
    candidate = note_trash_dir(data_dir) / f"{note_id}.json"
    return candidate if candidate.is_file() else None


# -------------------------------------------------------------- restore
def restore(data_dir: Path | str, kind: str, item_id: str) -> dict[str, Any] | None:
    """从回收站取回条目（返回原 payload）；不负责放回 store/文件系统。"""
    with _lock:
        existing = _load(data_dir)
        for index, entry in enumerate(existing):
            if entry.get("kind") == kind and entry.get("id") == item_id:
                del existing[index]
                _save(data_dir, existing)
                return entry
        return None


def restore_note_file(data_dir: Path | str, item_id: str) -> bool:
    """把报告文件移回 notes/ 目录。"""
    src = note_from_trash(data_dir, item_id)
    if src is None:
        return False
    dst = notes_dir(data_dir)
    dst.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(src), str(dst / src.name))
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- purge
def purge(data_dir: Path | str, kind: str, item_id: str) -> dict[str, Any] | None:
    """彻底删除单个条目：试卷交给 purger 物理删文件，其余直接弹出。"""
    entry = restore(data_dir, kind, item_id)  # 复用：从清单移除并返回条目
    if entry is None:
        return None
    if kind == "note":
        trash_file = note_from_trash(data_dir, item_id)
        if trash_file is not None:
            try:
                trash_file.unlink(missing_ok=True)
            except OSError:
                pass
    return entry


def empty(data_dir: Path | str) -> int:
    """清空回收站：删除所有条目 + 报告回收文件；返回删除数量。"""
    with _lock:
        existing = _load(data_dir)
        _save(data_dir, [])
    trash_dir = note_trash_dir(data_dir)
    if trash_dir.is_dir():
        shutil.rmtree(trash_dir, ignore_errors=True)
    return len(existing)


def purged_paper_ids(data_dir: Path | str) -> set[str]:
    """已软删除的试卷 id 集合（供 paperlib 列表过滤）。"""
    return {i.get("id", "") for i in items(data_dir, kind="paper")}
