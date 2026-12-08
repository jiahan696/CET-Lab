"""pdf_export.py — 错题本 / 单词本 / 学习报告导出 PDF（v1.3.0）。

* 纯本地渲染：reportlab + Windows 系统中文字体（微软雅黑/黑体/宋体自动探测
  内嵌）；无网络、无外部命令。
* 版式走苹果简约风：大标题 + 元信息行 + hairline 分割 + 分组白卡。
* 输出到 ``<data_dir>/exports/``，调用方负责提示与打开文件夹。
"""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

INK = colors.HexColor("#1D1D1F")
MUTED = colors.HexColor("#6E6E73")
FAINT = colors.HexColor("#9B9BA1")
ACCENT = colors.HexColor("#0A7AFF")
LINE = colors.HexColor("#D9D9DE")
TINT = colors.HexColor("#F2F2F7")
GRAY_TINT = colors.HexColor("#F7F7F9")

_FONT_READY = False
_FONT_REGULAR = "CetCJK"
_FONT_BOLD = "CetCJK-Bold"

_FONT_CANDIDATES: list[tuple[str, int | None]] = [
    ("msyh.ttc", 0),
    ("msyhl.ttc", 0),
    ("simhei.ttf", None),
    ("simsun.ttc", 0),
    ("simfang.ttf", None),
    ("deng.ttf", None),
]
_FONT_BOLD_CANDIDATES: list[tuple[str, int | None]] = [
    ("msyhbd.ttc", 0),
    ("simhei.ttf", None),
    ("simsun.ttc", 0),
]


def _register_fonts() -> bool:
    global _FONT_READY
    if _FONT_READY:
        return True
    import os
    import sys

    assets = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            assets = Path(meipass) / "assets" / "fonts"
    bundled = assets / "NotoSansSC-VF.ttf"
    regular_candidates: list[tuple[Path, int | None]] = []
    if bundled.is_file():
        regular_candidates.append((bundled, None))
    fonts = Path(os.getenv("WINDIR", r"C:\Windows")) / "Fonts"
    regular_candidates.extend((fonts / name, index) for name, index in _FONT_CANDIDATES)

    regular_path = None
    for path, index in regular_candidates:
        if not path.is_file():
            continue
        try:
            if index is None:
                pdfmetrics.registerFont(TTFont(_FONT_REGULAR, str(path)))
            else:
                pdfmetrics.registerFont(TTFont(_FONT_REGULAR, str(path), subfontIndex=index))
            regular_path = str(path)
            break
        except Exception:
            continue
    if regular_path is None:
        return False

    bold_path = None
    if bundled.is_file():
        # Use the same bundled Unicode font for headings. Mixing the regular
        # embedded face with an external YaHei TTC is exactly what corrupts
        # Chinese text on machines with different system fonts.
        try:
            pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(bundled)))
            bold_path = str(bundled)
        except Exception:
            bold_path = None
    if bold_path is None:
        for name, index in _FONT_BOLD_CANDIDATES:
            path = fonts / name
            if not path.is_file():
                continue
            try:
                if index is None:
                    pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(path)))
                else:
                    pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(path), subfontIndex=index))
                bold_path = str(path)
                break
            except Exception:
                continue
    if bold_path is None:
        # 机器上没有独立粗体字形：粗体回退为常规体，保证可导出而非报错
        pdfmetrics.registerFont(TTFont(_FONT_BOLD, regular_path))
    pdfmetrics.registerFontFamily(
        _FONT_REGULAR,
        normal=_FONT_REGULAR,
        bold=_FONT_BOLD,
        italic=_FONT_REGULAR,
        boldItalic=_FONT_BOLD,
    )
    _FONT_READY = True
    return True


def esc(text: Any) -> str:
    return html.escape(str(text if text is not None else ""))


def _styles() -> dict[str, ParagraphStyle]:
    base = dict(fontName=_FONT_REGULAR, textColor=INK, leading=20)
    return {
        "title": ParagraphStyle("title", fontName=_FONT_BOLD, fontSize=22, leading=30, textColor=INK),
        "subtitle": ParagraphStyle("subtitle", fontName=_FONT_REGULAR, fontSize=10.5, leading=16, textColor=MUTED),
        "h2": ParagraphStyle("h2", fontName=_FONT_BOLD, fontSize=15, leading=22, textColor=INK, spaceBefore=14, spaceAfter=6),
        "h3": ParagraphStyle("h3", fontName=_FONT_BOLD, fontSize=12.5, leading=18, textColor=INK, spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("body", fontSize=10.5, **base),
        "small": ParagraphStyle("small", fontName=_FONT_REGULAR, fontSize=9.5, leading=15, textColor=MUTED),
        "muted": ParagraphStyle("muted", fontName=_FONT_REGULAR, fontSize=9, leading=13, textColor=FAINT),
        "answer": ParagraphStyle("answer", fontName=_FONT_REGULAR, fontSize=10.5, leading=17, textColor=colors.HexColor("#1E9E56")),
        "wrong": ParagraphStyle("wrong", fontName=_FONT_REGULAR, fontSize=10.5, leading=17, textColor=colors.HexColor("#E0353B")),
        "bullet": ParagraphStyle("bullet", fontName=_FONT_REGULAR, fontSize=10.5, leading=18, textColor=INK, leftIndent=14, bulletIndent=4),
        "quote": ParagraphStyle("quote", fontName=_FONT_REGULAR, fontSize=10, leading=16, textColor=MUTED, leftIndent=10),
    }


def _doc(path: Path, title: str) -> SimpleDocTemplate:
    page_w, page_h = A4

    def _footer(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(16 * mm, 13.5 * mm, page_w - 16 * mm, 13.5 * mm)
        canvas.setFont(_FONT_REGULAR, 8.2)
        canvas.setFillColor(FAINT)
        canvas.drawString(16 * mm, 9.5 * mm, "CET Glass Lab · 本地生成")
        canvas.drawRightString(page_w - 16 * mm, 9.5 * mm, f"第 {canvas.getPageNumber()} 页")
        canvas.restoreState()

    return SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=18 * mm,
        bottomMargin=20 * mm,
        title=title,
        author="CET Glass Lab",
        onPage=_footer,
    )


def _header(story: list, title: str, subtitle: str) -> None:
    story.append(Paragraph(esc(title), _styles()["title"]))
    story.append(Spacer(1, 3))
    story.append(Paragraph(esc(subtitle), _styles()["subtitle"]))
    story.append(_hairline())
    story.append(Spacer(1, 10))


def _hairline() -> Table:
    line = Table([[""]], colWidths=[178 * mm], rowHeights=[1.2])
    line.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), ACCENT),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    )
    return line


def exports_dir(data_dir: Path | str) -> Path:
    directory = Path(data_dir) / "exports"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


# ------------------------------------------------------------- wrongbook
def export_wrongbook(
    data_dir: Path | str,
    rows: list[dict[str, Any]],
    *,
    title: str = "错题本",
) -> Path | None:
    """rows: [{number, category, section, question, material, options:[(k,text)],
    correct, last_answer, wrong_count, last_wrong_at, explanation, redo_count}]"""
    if not rows or not _register_fonts():
        return None
    from .utils import full_date

    latest = max((r.get("last_wrong_at", "") for r in rows), default="")
    stamp = full_date(latest) if latest else ""
    path = exports_dir(data_dir) / f"错题本_{len(rows)}题.pdf"
    styles = _styles()
    story: list[Any] = []
    _header(
        story,
        title,
        f"共 {len(rows)} 道错题" + (f" · 最近做错 {stamp}" if stamp else "") + " · CET Glass Lab",
    )
    for index, row in enumerate(rows, start=1):
        story.append(_wrong_block(styles, index, row))
    _doc(path, title).build(story)
    return path


def _wrong_block(styles: dict, index: int, row: dict[str, Any]) -> KeepTogether:
    flows: list[Any] = []
    meta_bits: list[str] = [f"第 {row.get('number', index)} 题"]
    if row.get("category"):
        meta_bits.append(str(row["category"]))
    if row.get("section"):
        meta_bits.append(str(row["section"]))
    if row.get("wrong_count"):
        meta_bits.append(f"做错 {row['wrong_count']} 次")
    if row.get("redo_count"):
        meta_bits.append(f"重做 {row['redo_count']} 次")
    head = Paragraph(
        f'<font color="#9B9BA1">{esc(" · ".join(meta_bits))}</font>',
        styles["small"],
    )
    flows.append(head)
    material = str(row.get("material") or "").strip()
    if material:
        flows.append(Paragraph(esc(material), styles["body"]))
        flows.append(Spacer(1, 4))
    flows.append(Paragraph(esc(row.get("question", "")), styles["body"]))
    flows.append(Spacer(1, 4))
    for key, option_text in row.get("options", []) or []:
        flows.append(Paragraph(f"<b>{esc(key)}</b>．{esc(option_text)}", styles["body"]))
    correct = "、".join(a for a in row.get("correct", []) or [])
    wrong = "、".join(a for a in row.get("last_answer", []) or [])
    answer_line = Table(
        [[
            Paragraph(f'正确答案：<b>{esc(correct or "—")}</b>', styles["answer"]),
            Paragraph(f"你的答案：<b>{esc(wrong or '未作答')}</b>", styles["wrong"]),
        ]],
        colWidths=[89 * mm, 89 * mm],
    )
    answer_line.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#E1F6EA")),
            ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#FDEBEB")),
            ("BOX", (0, 0), (-1, -1), 0.6, LINE),
            ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ])
    )
    flows.append(Spacer(1, 4))
    flows.append(answer_line)
    explanation = str(row.get("explanation") or "").strip()
    if explanation:
        box = Table(
            [[Paragraph(esc(explanation), styles["small"])]],
            colWidths=[178 * mm],
        )
        box.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), GRAY_TINT),
                ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ])
        )
        flows.append(Spacer(1, 5))
        flows.append(box)
    flows.append(Spacer(1, 12))
    return KeepTogether(flows)


# ------------------------------------------------------------- wordbook
def export_wordbook(data_dir: Path | str, words: list[dict[str, Any]]) -> Path | None:
    if not words or not _register_fonts():
        return None
    path = exports_dir(data_dir) / f"单词本_{len(words)}词.pdf"
    styles = _styles()
    story: list[Any] = []
    _header(story, "单词本", f"共 {len(words)} 个词条 · CET Glass Lab")
    for word in words:
        story.append(_word_block(styles, word))
    _doc(path, "单词本").build(story)
    return path


def _word_block(styles: dict, word: dict[str, Any]) -> KeepTogether:
    term = str(word.get("term", "")).strip() or "(未命名)"
    bits: list[str] = []
    if word.get("part_of_speech"):
        bits.append(str(word["part_of_speech"]))
    if word.get("phonetic"):
        bits.append(str(word["phonetic"]))
    if word.get("added_at"):
        from .utils import short_date

        bits.append(short_date(str(word["added_at"])))
    head = Paragraph(
        f'<font name="{_FONT_BOLD}" size="15">{esc(term)}</font>'
        + (f' <font color="#6E6E73" size="10">{esc(" · ".join(bits))}</font>' if bits else ""),
        styles["body"],
    )
    flows: list[Any] = [head, Spacer(1, 2)]
    if word.get("translation"):
        flows.append(Paragraph(esc(word["translation"]), styles["body"]))
    if word.get("example"):
        flows.append(Paragraph("例句：" + esc(word["example"]), styles["quote"]))
    card = Table([[flows]], colWidths=[178 * mm])
    card.setStyle(
        TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.6, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ])
    )
    return KeepTogether([card, Spacer(1, 8)])


# ---------------------------------------------------------------- note
def export_note(data_dir: Path | str, note: dict[str, Any]) -> Path | None:
    markdown = str(note.get("markdown") or "").strip()
    if not markdown or not _register_fonts():
        return None
    title = str(note.get("title") or "学习报告")
    kind = str(note.get("kind") or "")
    level = str(note.get("level") or "")
    safe_name = re.sub(r'[\\/:*?"<>|]', "-", title)[:40] or "报告"
    path = exports_dir(data_dir) / f"{safe_name}.pdf"
    styles = _styles()
    story: list[Any] = []
    meta_bits = [b for b in (kind, level, note.get("created_at", "")) if b]
    _header(story, title, " · ".join(meta_bits) + " · CET Glass Lab")
    story.extend(_markdown_flows(markdown, styles))
    _doc(path, title).build(story)
    return path


_TABLE_SPLIT = re.compile(r"^\s*\|(.+)\|\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}.*\|")


def _inline(text: str) -> str:
    """极简行内规则：**bold** 与 *italic* → PDF 富文本。"""
    text = esc(text)
    text = re.sub(r"\*\*(.+?)\*\*", rf'<font name="{_FONT_BOLD}">\1</font>', text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"`([^`]+)`", r"<font face='Courier'>\1</font>", text)
    return text


def _markdown_flows(markdown: str, styles: dict) -> list[Any]:
    flows: list[Any] = []
    lines = markdown.splitlines()
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("```"):
            index += 1
            code: list[str] = []
            while index < total and not lines[index].strip().startswith("```"):
                code.append(lines[index])
                index += 1
            index += 1
            for code_line in code:
                flows.append(Paragraph(esc(code_line), styles["small"]))
            continue
        if stripped in ("---", "***", "___"):
            flows.append(Spacer(1, 4))
            flows.append(_hairline())
            flows.append(Spacer(1, 6))
            index += 1
            continue
        if stripped.startswith("#"):
            level = len(stripped[: len(stripped) - len(stripped.lstrip("#"))])
            text = _inline(stripped.lstrip("#").strip())
            style = styles["h2"] if level <= 2 else styles["h3"] if level == 3 else styles["body"]
            flows.append(Paragraph(text, style))
            index += 1
            continue
        if stripped.startswith((">", "＞")):
            flows.append(Paragraph(_inline(stripped.lstrip("> ").strip()), styles["quote"]))
            index += 1
            continue
        if stripped.startswith(("- ", "* ", "• ")) or re.match(r"^\d+[\.、]", stripped):
            text = _inline(stripped[2:].strip() if stripped[0] in "-*•" else re.sub(r"^\d+[\.、]\s*", "", stripped))
            marker = "•" if stripped[0] in "-*•" else re.match(r"^(\d+)[\.、]", stripped).group(1) + "."  # type: ignore[union-attr]
            flows.append(Paragraph(f"<bullet>{marker}</bullet>{text}", styles["bullet"]))
            index += 1
            continue
        if stripped.startswith("|") and _TABLE_SPLIT.match(line):
            rows: list[list[str]] = []
            while index < total and lines[index].strip().startswith("|"):
                row_line = lines[index].strip()
                if not _TABLE_SEP.match(row_line):
                    cells = [
                        _inline(cell.strip())
                        for cell in _TABLE_SPLIT.match(row_line).group(1).split("|")  # type: ignore[union-attr]
                    ]
                    rows.append(cells)
                index += 1
            if rows:
                flows.append(_md_table(rows, styles))
            continue
        flows.append(Paragraph(_inline(stripped), styles["body"]))
        index += 1
    return flows


def _md_table(rows: list[list[str]], styles: dict) -> Table:
    col_count = max(len(r) for r in rows)
    normalized = [r + [""] * (col_count - len(r)) for r in rows]
    data = [
        [Paragraph(cell, styles["small"]) for cell in row]
        for row in normalized
    ]
    table = Table(data, colWidths=[178 * mm / col_count] * col_count, repeatRows=1)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("BACKGROUND", (0, 0), (-1, 0), TINT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
    ]
    table.setStyle(TableStyle(style))
    return table
