"""vocab.py — 内置四六级词库（assets/vocab/*.csv）加载与检索。

v1.4.1 起基于 ECDICT（MIT，skywind3000）大纲标签扩充：核心词库（sjzu-cet-express
同源 1842/1350，含词根/主题/频级）原样保留，另按 cet4/cet6 大纲标签补足
CET4 2189 / CET6 1255 词（音标/词性/释义，频级标「大纲」），合计
CET4 4031 / CET6 2605 词。CSV 八列：单词,音标,词性,释义,词根词缀,主题,频级,级别。
全部离线：查词、前缀联想、高频词导出均不依赖网络；AI 仅作可选增强
（例句/派生词，见 ai_agent.word_details）。
"""
from __future__ import annotations

import csv
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

FREQ_ORDER = {"高频": 0, "中频": 1, "低频": 2, "大纲": 3}
LEVELS = ("CET4", "CET6")


@dataclass(slots=True)
class WordEntry:
    term: str
    phonetic: str = ""
    pos: str = ""
    translation: str = ""
    root: str = ""
    theme: str = ""
    freq: str = ""
    level: str = ""

    def row(self) -> list[str]:
        return [
            self.term,
            self.phonetic,
            self.pos,
            self.translation,
            self.root,
            self.theme,
            self.freq,
            self.level,
        ]


def vocab_assets_dir() -> Path:
    """词库 CSV 目录：FLET_ASSETS_DIR → 模块相对 → PyInstaller 解包目录。"""
    env_assets = os.getenv("FLET_ASSETS_DIR")
    if env_assets:
        candidate = Path(env_assets) / "vocab"
        if candidate.exists():
            return candidate
    module = Path(__file__).resolve().parent.parent / "assets" / "vocab"
    if module.exists():
        return module
    if getattr(sys, "_MEIPASS", None):
        candidate = Path(sys._MEIPASS) / "assets" / "vocab"
        if candidate.exists():
            return candidate
    return module


_CACHE: dict[str, list[WordEntry]] = {}


def _load_level(level: str) -> list[WordEntry]:
    key = level.upper()
    if key in _CACHE:
        return _CACHE[key]
    path = vocab_assets_dir() / f"vocab-{key.lower()}.csv"
    entries: list[WordEntry] = []
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                if len(row) < 4 or not row[0].strip():
                    continue
                cells = [c.strip() for c in row]
                while len(cells) < 8:
                    cells.append("")
                entries.append(
                    WordEntry(
                        term=cells[0],
                        phonetic=cells[1],
                        pos=cells[2],
                        translation=cells[3],
                        root=cells[4],
                        theme=cells[5],
                        freq=cells[6],
                        level=cells[7] or key,
                    )
                )
    _CACHE[key] = entries
    return entries


def entries(level: str) -> list[WordEntry]:
    """某级别的全部词条（保持词库原序）。level: CET4 | CET6。"""
    return list(_load_level(level))


def all_entries() -> list[WordEntry]:
    out: list[WordEntry] = []
    for lv in LEVELS:
        out.extend(_load_level(lv))
    return out


def lookup(term: str) -> WordEntry | None:
    """精确查词（不区分级别、大小写；六级优先级不敏感，返回首个命中）。"""
    key = (term or "").strip().lower()
    if not key:
        return None
    for lv in LEVELS:
        for e in _load_level(lv):
            if e.term.lower() == key:
                return e
    return None


def prefix_search(prefix: str, *, limit: int = 20) -> list[WordEntry]:
    """前缀联想（前缀匹配，四级在前；跨级同名词条去重）。"""
    q = (prefix or "").strip().lower()
    if not q:
        return []
    hits: list[WordEntry] = []
    seen: set[str] = set()
    for lv in LEVELS:
        for e in _load_level(lv):
            key = e.term.lower()
            if key in seen or not key.startswith(q):
                continue
            seen.add(key)
            hits.append(e)
            if len(hits) >= limit:
                return hits
    return hits


def _freq_sorted(level: str) -> list[WordEntry]:
    rows = _load_level(level)
    return sorted(rows, key=lambda e: (FREQ_ORDER.get(e.freq, 9), rows.index(e)))


def top_frequency(level: str, count: int) -> list[WordEntry]:
    """高频优先取前 count 个（频级 高>中>低，同级保持词库原序）。"""
    return _freq_sorted(level)[: max(0, int(count))]


def export_csv(data_dir: Path, level: str, *, top: int | None = None, label: str = "") -> Path | None:
    """把词库导出为 UTF-8-BOM CSV（Excel 可直接打开）到 `<data_dir>/exports/`。

    * top=None：全部词条；top=1500：高频优先取前 1500。
    * label：文件名标签（如 cet4-high-freq-1500）。
    """
    lv = level.upper()
    if lv not in LEVELS:
        return None
    rows = _freq_sorted(lv) if top else _load_level(lv)
    if top:
        rows = rows[: max(0, int(top))]
    if not rows:
        return None
    tag = label or (f"{lv.lower()}-{len(rows)}" if not top else f"{lv.lower()}-top{top}")
    out_dir = Path(data_dir) / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"vocab-{tag}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["单词", "音标", "词性", "释义", "词根词缀", "主题", "频级", "级别"])
        for e in rows:
            writer.writerow(e.row())
    return path


def stats() -> dict:
    """词库规模统计（设置/关于页展示用）。"""
    out: dict[str, int] = {}
    for lv in LEVELS:
        rows = _load_level(lv)
        out[f"{lv}_total"] = len(rows)
        out[f"{lv}_high"] = sum(1 for e in rows if e.freq == "高频")
    return out
