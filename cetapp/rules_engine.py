"""rules_engine.py — 本地规则解析引擎（移植自 sjzu-cet-express 技能 v2.2 的引擎链）。

链路：三级 PDF 提取 → paper.txt → 结构解析（gaps 即停、不猜测）→ KEYS 栅格抽样
校验 → 正文段落切分 → 转换为 ``cet-glass-paper/v1`` 试卷 JSON。

设计约束（与技能侧铁律一致）：
  * 全程本地、零网络、零 AI；AI 只做可选增强（解析/范文，见 pdf_import.enrich_with_ai）。
  * PDF 引擎三级降级：pdftotext(-layout) → PyMuPDF（可选依赖）→ pypdf（既有依赖兜底）。
  * 任何题目/选项/答案提取不全 → 记入 gaps 精确题号与行号，绝不编造补写；
    gaps 非空时上层回退旧导入链路（parse_cet_text + AI），行为零变化。
  * 「无听力试卷」（部分六级第三套）：Part II 缺失且无听力题 → 保留 0 题听力区，
    答案允许 26-55 完整；与既有 parse_cet_text 的 has_listening 语义对齐。

来源：技能包 scripts/extract_pdf.py（提取与段落切分）、build_data.py（结构解析）、
check.py（KEYS 栅格抽样比对）逐函数移植，规则保持不变；to_paper_json 为本仓库新增。
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from .paperlib import PAPER_SCHEMA
from .utils import now_iso, uid

ENGINE_NAME = "rules-engine/1.0 (sjzu-cet-express v2.2 port)"

# ---------------------------------------------------------------- 提取：三级引擎
PDFTOTEXT_GLOBS = (
    r"E:\latex\texlive\*\bin\windows\pdftotext.exe",
    r"C:\Program Files\*\poppler*\pdftotext.exe",
    r"C:\Program Files (x86)\*\poppler*\pdftotext.exe",
)


def find_pdftotext() -> str | None:
    exe = shutil.which("pdftotext")
    if exe:
        return exe
    for pat in PDFTOTEXT_GLOBS:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[0]
    return None


def pdftotext_pages(pdf_path: Path) -> list[tuple[int, list[str]]] | None:
    exe = find_pdftotext()
    if not exe:
        return None
    try:
        cp = subprocess.run([exe, "-layout", str(pdf_path), "-"], capture_output=True, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return None
    text = cp.stdout.decode("utf-8", errors="replace")
    if not text.strip():
        return None
    pages: list[tuple[int, list[str]]] = []
    for i, chunk in enumerate(text.split("\f"), 1):
        lns = [ln.rstrip() for ln in chunk.splitlines()]
        if any(ln.strip() for ln in lns):
            pages.append((i, lns))
    return pages


def pymupdf_pages(pdf_path: Path) -> list[tuple[int, list[str]]] | None:
    try:
        import pymupdf  # type: ignore
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError:
            return None
    doc = pymupdf.open(str(pdf_path))
    pages: list[tuple[int, list[str]]] = []
    for i, page in enumerate(doc):
        text = page.get_text("text")
        pages.append((i + 1, [ln.rstrip() for ln in text.splitlines()]))
    doc.close()
    return pages if pages else None


def pypdf_pages(pdf_path: Path) -> list[tuple[int, list[str]]] | None:
    """第三档兜底：pypdf（本仓库既有依赖），质量弱于前两档。"""
    try:
        reader = PdfReader(str(pdf_path))
    except Exception:
        return None
    pages: list[tuple[int, list[str]]] = []
    for i, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        pages.append((i, [ln.rstrip() for ln in text.splitlines()]))
    return pages if any(any(ln.strip() for ln in lns) for _, lns in pages) else None


def find_header_footer(pages: list[tuple[int, list[str]]]) -> set[str]:
    firsts: dict[str, int] = {}
    lasts: dict[str, int] = {}
    nonempty = [lns for _, lns in pages if [l for l in lns if l.strip()]]
    n_pages = max(1, len(nonempty))
    for lns in nonempty:
        first = next((l for l in lns if l.strip()), "")
        last = next((l for l in reversed(lns) if l.strip()), "")
        firsts[first] = firsts.get(first, 0) + 1
        lasts[last] = lasts.get(last, 0) + 1
    thresh = n_pages * 0.6
    return {t for t, c in firsts.items() if t and c >= thresh} | {
        t for t, c in lasts.items() if t and c >= thresh
    }


def fix_hyphen_breaks(lines: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(lines):
        cur = lines[i]
        m = re.search(r"([A-Za-z])-\s*$", cur)
        if m and i + 1 < len(lines):
            nxt = lines[i + 1].lstrip()
            if nxt and nxt[0].islower():
                merged = cur[: m.start()] + cur[m.start() :].rstrip("-").rstrip() + nxt
                out.append(merged)
                i += 2
                continue
        out.append(cur)
        i += 1
    return out


def normalize_option_letters(lines: list[str]) -> list[str]:
    return [re.sub(r"^(\s*)([A-O])([\)\）、，,]\s+)", r"\1\2. ", ln) for ln in lines]


GARBAGE_PUNCT = "：；，。、•©®™■◆▪…～"


def suspected_garbled(lines: list[str]) -> int:
    n = 0
    for ln in lines:
        s = ln.strip()
        if len(s) > 20 and not re.search(r"[A-Za-z]", s):
            if sum(s.count(c) for c in GARBAGE_PUNCT) >= 3:
                n += 1
    return n


def process_pdf(pdf_path: Path) -> tuple[str | None, dict[str, Any], str]:
    """引擎选择：pdftotext → PyMuPDF → pypdf；返回 (paper.txt 文本, 统计, 引擎名)。"""
    engine = "pdftotext"
    pages = pdftotext_pages(pdf_path)
    if pages is not None:
        garbled = sum(suspected_garbled([l for l in lns if l.strip()]) for _, lns in pages)
        total_lines = sum(1 for _, lns in pages for l in lns if l.strip())
        if total_lines and garbled / total_lines > 0.3:
            pages = None  # 乱码率高，降级尝试
    if pages is None:
        pages = pymupdf_pages(pdf_path)
        engine = "pymupdf"
    if pages is None:
        pages = pypdf_pages(pdf_path)
        engine = "pypdf"
    if pages is None:
        return None, {}, engine
    hf = find_header_footer(pages)
    cleaned_pages, garbled_total = [], 0
    for pno, lns in pages:
        kept = [l for l in lns if (not l.strip()) or l.strip() not in hf]
        kept = fix_hyphen_breaks(kept)
        kept = normalize_option_letters(kept)
        garbled_total += suspected_garbled(kept)
        cleaned_pages.append((pno, kept))
    body = "\n".join("--- [PAGE %d] ---\n%s" % (pno, "\n".join(lns)) for pno, lns in cleaned_pages)
    stats = dict(pages=len(cleaned_pages), chars=len(body), garbled=garbled_total,
                 header_footer=len(hf), engine=engine)
    return body, stats, engine


# ---------------------------------------------------------------- 结构解析（build_data 移植）
PAGE_RE = re.compile(r"---\s*\[PAGE \d+\]\s*---")
ANCHOR_RE = re.compile(
    r"^(Passage\s+(One|Two|Three)|Questions\s+\d+\s+to\s+\d+|Section\s+[A-C]|Part\s+[IVX]+|KEYS)\b"
)
QN_RE = re.compile(r"^(\d{1,2})[.、]\s*(.*)$")
OPT_SEP = "[.、）),，]"
SPLIT_RE = re.compile(r"\s{2,}(?=[A-O]" + OPT_SEP + ")")
OPT_RE = re.compile(r"^([A-O])" + OPT_SEP + r"\s*(\S.*)$")
BANK_RE = re.compile(r"^([A-O])" + OPT_SEP + r"\s*(\S+)$")
NUM_ROW_RE = re.compile(r"^(\d{1,2})(\s+\d{1,2})*$")
LET_ROW_RE = re.compile(r"^([A-O])(\s+[A-O])*$")
ANS_LINE_RE = re.compile(r"^(\d{1,2})[.、\s]+([A-O])$")
STMT_RE = re.compile(r"^(3[6-9]|4[0-5])[.、]\s")
LETTERS = "ABCDEFGHIJKLMNO"


def clean_lines(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for i, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s or PAGE_RE.fullmatch(s):
            continue
        out.append((i, s))
    return out


def find_lno(lines: list[tuple[int, str]], pattern: str, after_lno: int = 0) -> int | None:
    for lno, s in lines:
        if lno > after_lno and re.search(pattern, s):
            return lno
    return None


def zone(lines: list[tuple[int, str]], lo: int | None, hi: int | None) -> list[tuple[int, str]]:
    lo = lo if lo is not None else 0
    hi = hi if hi is not None else len(lines) + 1
    return [(l, s) for (l, s) in lines if lo < l < hi]


def split_fragments(s: str) -> list[str]:
    return [f.strip() for f in SPLIT_RE.split(s) if f.strip()]


def parse_keys_grid(text: str) -> dict[int, str]:
    keys: dict[int, str] = {}
    nums: list[int] = []
    lets: list[str] = []

    def flush() -> None:
        nonlocal nums, lets
        if nums and len(nums) == len(lets):
            for n, a in zip(nums, lets):
                keys[n] = a
        nums, lets = [], []

    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        if NUM_ROW_RE.fullmatch(s):
            nums.extend(int(x) for x in s.split())
        elif LET_ROW_RE.fullmatch(s):
            lets.extend(x for x in s.split())
        else:
            flush()
    flush()
    return keys


def parse_answer_lines(text: str) -> dict[int, str]:
    keys: dict[int, str] = {}
    for ln in text.splitlines():
        m = ANS_LINE_RE.match(ln.strip())
        if m:
            n = int(m.group(1))
            if 1 <= n <= 55:
                keys[n] = m.group(2)
    return keys


def paragraphs_from_lines(lines: list[str]) -> tuple[list[str], bool]:
    """阅读原文段落切分：空行分段 → 句末标点聚合（≤220 字符、1–3 句）→ 单段兜底。"""
    cleaned = [ln.rstrip() for ln in lines if not PAGE_RE.fullmatch(ln.strip())]
    blocks, cur = [], []
    for ln in cleaned:
        s = ln.strip()
        if s:
            cur.append(s)
        elif cur:
            blocks.append(" ".join(cur))
            cur = []
    if cur:
        blocks.append(" ".join(cur))
    if not blocks:
        return [], True
    if len(blocks) >= 2:
        return blocks, False
    text = blocks[0]
    sents = [s.strip() for s in re.split(r"(?<=[.!?。？！])\s+", text) if s.strip()]
    merged: list[str] = []
    for s in sents:
        if merged and len(merged[-1]) < 20:
            merged[-1] = merged[-1] + " " + s
        else:
            merged.append(s)
    paras: list[str] = []
    curp: list[str] = []
    nchars = nsent = 0
    for s in merged:
        if curp and (nchars + len(s) > 220 or nsent >= 3):
            paras.append(" ".join(curp))
            curp, nchars, nsent = [], 0, 0
        curp.append(s)
        nchars += len(s)
        nsent += 1
    if curp:
        paras.append(" ".join(curp))
    paras = [p for p in paras if p.strip()]
    if len(paras) >= 2:
        return paras, False
    return ([text] if text else []), True


def _tail_after_keys(paper_text: str) -> tuple[int | None, str]:
    lines = paper_text.splitlines()
    tail_start = None
    for i, ln in enumerate(lines):
        if ln.strip().rstrip(":") == "KEYS":
            tail_start = i + 1
    return tail_start, "\n".join(lines[tail_start:]) if tail_start is not None else ""


def resolve_answers(
    paper_text: str,
    ans_text: str,
    gaps: list[dict[str, Any]],
    *,
    require_full: bool = True,
) -> list[str] | None:
    """ANSW：paper KEYS 栅格 > ans 文本（栅格或逐行）> paper 逐行。

    require_full=False（无听力卷）时接受 26-55 完整、1-25 留空。
    """
    tail_start, tail = _tail_after_keys(paper_text)
    if tail:
        grid = parse_keys_grid(tail)
        if len(grid) >= 55:
            return [grid.get(n, "") for n in range(1, 56)]
    for label, txt in (("ans", ans_text), ("paper-lines", paper_text)):
        if not txt:
            continue
        got = parse_keys_grid(txt) if label == "ans" else {}
        if not got:
            got = parse_answer_lines(txt)
        if len(got) >= 55:
            return [got.get(n, "") for n in range(1, 56)]
        if not require_full and got:
            arr = [got.get(n, "") for n in range(1, 56)]
            if all(a for a in arr[25:]):
                return arr
    if not require_full:
        # 无听力卷的 KEYS 可能只列 26-55：栅格重试部分模式
        if tail:
            grid = parse_keys_grid(tail)
            arr = [grid.get(n, "") for n in range(1, 56)]
            if all(a for a in arr[25:]):
                return arr
    gaps.append(
        {
            "type": "answers",
            "no": 0,
            "line": tail_start or 0,
            "reason": "答案不可解析：无 KEYS 栅格，答案册未提供且无逐行答案（answersMissing）",
        }
    )
    return None


def _clean_text(s: str) -> str:
    return str(s).replace("。", ".").strip()


def parse_choice_zone(lines: list[tuple[int, str]], lo: int, hi: int):
    starts: list[tuple[int, int, str]] = []
    for lno, s in lines:
        m = QN_RE.match(s)
        if m:
            n = int(m.group(1))
            if lo <= n <= hi:
                starts.append((lno, n, m.group(2).strip()))
    qs: dict[int, dict[str, Any]] = {}
    gaps: list[dict[str, Any]] = []
    seen: set[int] = set()
    for idx, (lno, n, rest) in enumerate(starts):
        nxt = starts[idx + 1][0] if idx + 1 < len(starts) else None
        opts: dict[str, str] = {}
        stem_parts: list[str] = []
        last_opt = None
        for frag in split_fragments(rest):
            m = OPT_RE.match(frag)
            if m and m.group(1) in "ABCD":
                opts[m.group(1)] = _clean_text(m.group(2))
                last_opt = m.group(1)
            else:
                stem_parts.append(frag)
        for li, s in lines:
            if li <= lno or (nxt is not None and li >= nxt):
                continue
            if ANCHOR_RE.match(s):
                break
            for frag in split_fragments(s):
                m = OPT_RE.match(frag)
                if m and m.group(1) in "ABCD":
                    opts.setdefault(m.group(1), _clean_text(m.group(2)))
                    last_opt = m.group(1)
                elif last_opt:
                    opts[last_opt] = _clean_text(opts[last_opt] + " " + frag)
                else:
                    stem_parts.append(frag)
        seen.add(n)
        bad = [l for l in "ABCD" if not opts.get(l, "").strip()]
        if bad:
            gaps.append(
                {"type": "options", "no": n, "line": lno,
                 "reason": "选项不足 4 个非空（缺 %s）" % "、".join(bad)}
            )
        else:
            qs[n] = {
                "stem": re.sub(r"\s{2,}", " ", " ".join(stem_parts)).strip(),
                "options": [opts["A"], opts["B"], opts["C"], opts["D"]],
                "line": lno,
            }
    for n in range(lo, hi + 1):
        if n not in seen:
            gaps.append({"type": "question-missing", "no": n, "line": 0, "reason": "题号行未在分区中定位到"})
    return qs, gaps


def parse_bank_zone(lines: list[tuple[int, str]]) -> dict[str, str]:
    bank: dict[str, str] = {}
    for lno, s in lines:
        for frag in split_fragments(s):
            m = BANK_RE.match(frag)
            if m:
                bank.setdefault(m.group(1), m.group(2).strip())
    return bank


def parse_match_zone(lines: list[tuple[int, str]]):
    starts: list[tuple[int, int, str]] = []
    for lno, s in lines:
        m = QN_RE.match(s)
        if m:
            n = int(m.group(1))
            if 36 <= n <= 45:
                starts.append((lno, n, m.group(2).strip()))
    sts: dict[int, str] = {}
    gaps: list[dict[str, Any]] = []
    seen: set[int] = set()
    for idx, (lno, n, rest) in enumerate(starts):
        nxt = starts[idx + 1][0] if idx + 1 < len(starts) else None
        parts = [rest]
        for li, s in lines:
            if li <= lno or (nxt is not None and li >= nxt):
                continue
            if QN_RE.match(s):
                break
            parts.append(s)
        seen.add(n)
        sts[n] = _clean_text(re.sub(r"\s{2,}", " ", " ".join(parts)))
        if not sts[n]:
            gaps.append({"type": "match-empty", "no": n, "line": lno, "reason": "陈述句为空"})
    for n in range(36, 46):
        if n not in seen:
            gaps.append({"type": "match-missing", "no": n, "line": 0, "reason": "陈述行未定位到"})
    return sts, gaps


def infer_meta(lines: list[tuple[int, str]], level_arg: str | None, title_arg: str | None):
    head = " ".join(s for _, s in lines[:3])
    m_lvl = re.search(r"(四级|六级)", head)
    m_ym = re.search(r"(\d{4})\s*年\s*(\d+)\s*月", head)
    m_set = re.search(r"第(.{1,2})套", head)
    level = level_arg or ("CET4" if m_lvl and m_lvl.group(1) == "四级" else "CET6" if m_lvl else "")
    title = title_arg
    if not title and m_ym and m_set and m_lvl:
        title = "%s年%s月%s第%s套·仿真刷题" % (m_ym.group(1), m_ym.group(2), m_lvl.group(1), m_set.group(1))
    return level, title or ""


def build_quiz_data(
    paper_text: str,
    ans_text: str = "",
    level_arg: str | None = None,
    title_arg: str | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], dict[str, Any]]:
    """paper.txt → quiz-data 结构 + gaps。无听力卷（无 Part II 锚点且零听力题）自动放行。"""
    t0 = time.time()
    lines = clean_lines(paper_text)
    gaps: list[dict[str, Any]] = []

    p2 = find_lno(lines, r"^Part\s+II\b")
    p3 = find_lno(lines, r"^Part\s+III\b", p2 or 0)
    p4 = find_lno(lines, r"^Part\s+IV\b", p3 or 0)
    sa = find_lno(lines, r"^Section\s+A\b", p3 or 0)
    sb = find_lno(lines, r"^Section\s+B\b", sa or 0)
    sc = find_lno(lines, r"^Section\s+C\b", sb or 0)

    level, title = infer_meta(lines, level_arg, title_arg)
    if not title:
        gaps.append({"type": "meta", "no": 0, "line": 1, "reason": "首页标题无法推断且未提供标题（title 缺失）"})
    if not level:
        gaps.append({"type": "meta", "no": 0, "line": 1, "reason": "级别无法推断且未提供级别（level 缺失）"})

    listen: dict[int, Any] = {}
    l_gaps: list[dict[str, Any]] = []
    if p2 and p3:
        listen, l_gaps = parse_choice_zone(zone(lines, p2, p3), 1, 25)
    elif p2 or p3:
        l_gaps = [{"type": "zone", "no": 0, "line": p2 or p3 or 0,
                   "reason": "Part II/Part III 锚点不成对，听力分区不可用"}]
    # 无听力卷放行：Part II 缺失或整卷无听力题（题号缺失型 gaps 全部清除）
    listen_absent = (not listen) and (
        p2 is None or all(g["type"] == "question-missing" for g in l_gaps)
    )
    if listen_absent:
        l_gaps = []
    gaps += l_gaps

    answers = resolve_answers(paper_text, ans_text, gaps, require_full=not listen_absent)

    bank: dict[str, str] = {}
    if sa and sb:
        bank = parse_bank_zone(zone(lines, sa, sb))
    letters = sorted(bank.keys())
    if letters != list(LETTERS):
        gaps.append(
            {"type": "bank", "no": 0, "line": sa or 0,
             "reason": "词库应为 A-O 15 词唯一（当前 %d 个：%s）" % (len(letters), "".join(letters) or "空")}
        )

    match: dict[int, str] = {}
    m_gaps: list[dict[str, Any]] = []
    if sb and sc:
        match, m_gaps = parse_match_zone(zone(lines, sb, sc))
    else:
        m_gaps = [{"type": "zone", "no": 0, "line": sb or 0, "reason": "Section B/C 锚点缺失，匹配分区不可用"}]
    gaps += m_gaps

    rc: dict[int, Any] = {}
    r_gaps: list[dict[str, Any]] = []
    if sc and p4:
        rc, r_gaps = parse_choice_zone(zone(lines, sc, p4), 46, 55)
    else:
        r_gaps = [{"type": "zone", "no": 0, "line": sc or 0, "reason": "Section C/Part IV 锚点缺失，阅读分区不可用"}]
    gaps += r_gaps

    complete_q = len(listen) + len(rc) + len(match)
    confidence = "高" if not gaps else ("中" if all(g["type"] in ("answers", "meta") for g in gaps) else "低")

    data = None
    if not gaps and answers:
        data = {
            "meta": {"level": level, "title": title, "total": 55,
                      "durationMin": 130 if level == "CET6" else 125},
            "ANSW": answers,
            "LISTEN": [listen[n]["options"] for n in range(1, 26)] if listen else [],
            "RC": [[rc[n]["stem"], rc[n]["options"]] for n in range(46, 56)],
            "MATCH": [match[n] for n in range(36, 46)],
            "BANK": [[l, bank[l]] for l in LETTERS],
        }

    stats = {
        "level": level, "title": title,
        "LISTEN": len(listen), "RC": len(rc), "MATCH": len(match),
        "BANK": len(bank), "answers": sum(1 for a in (answers or []) if a in list(LETTERS)),
        "complete": complete_q, "gaps": len(gaps), "listenAbsent": listen_absent,
        "confidence": confidence, "elapsed": round(time.time() - t0, 2),
    }
    return data, gaps, stats


# ---------------------------------------------------------------- KEYS 校验（check.py 移植）
def check_quiz_data(data: dict[str, Any], paper_text: str) -> list[str]:
    """结构与答案校验，返回 FAIL 行列表（空列表 = 全过）。"""
    fails: list[str] = []
    meta = data.get("meta", {})
    answ = data.get("ANSW", [])
    listen = data.get("LISTEN", [])
    rc = data.get("RC", [])
    match = data.get("MATCH", [])
    bank = data.get("BANK", [])

    if meta.get("total") != 55:
        fails.append("meta.total != 55")
    if not isinstance(answ, list) or len(answ) != 55:
        fails.append("ANSW 数组长度 != 55")
        return fails
    badv = [i + 1 for i, v in enumerate(answ) if not re.fullmatch(r"[A-O]", str(v))]
    listen_absent = not listen
    if badv and not (listen_absent and all(n <= 25 for n in badv)):
        fails.append("ANSW 值域异常题号 %r" % badv[:5])
    if not listen_absent and len(listen) != 25:
        fails.append("LISTEN != 25（实际 %d）" % len(listen))
    if listen and not all(
        isinstance(q, list) and len(q) == 4 and all(isinstance(o, str) and o.strip() for o in q)
        for q in listen
    ):
        fails.append("LISTEN 每题需 4 个非空选项")
    if len(rc) != 10:
        fails.append("RC != 10（实际 %d）" % len(rc))
    if not all(
        isinstance(q, list) and len(q) == 2 and isinstance(q[0], str) and q[0].strip()
        and isinstance(q[1], list) and len(q[1]) == 4 and all(o.strip() for o in q[1])
        for q in rc
    ):
        fails.append("RC 每题需 [题干, 4 选项] 非空")
    if not (len(match) == 10 and all(isinstance(s, str) and s.strip() for s in match)):
        fails.append("MATCH != 10 句非空")
    if len(bank) != 15:
        fails.append("BANK != 15")
    letters = [w[0] for w in bank if isinstance(w, list) and len(w) == 2]
    if not (len(letters) == 15 and len(set(letters)) == 15):
        fails.append("BANK 字母 A-O 唯一性不满足")

    # KEYS 栅格抽样比对（抽 10 题；无听力卷只抽 26-55）
    tail_start, tail = _tail_after_keys(paper_text)
    if tail:
        keymap = parse_keys_grid(tail)
        sample = [1, 7, 13, 19, 25, 31, 37, 43, 49, 55] if listen else [26, 31, 37, 43, 49, 55]
        diffs = [n for n in sample if n in keymap and str(answ[n - 1]) != keymap[n]]
        miss = [n for n in sample if n not in keymap]
        if diffs or miss:
            fails.append("KEYS 抽样不一致 %r 缺失 %r" % (diffs, miss))
    else:
        fails.append("未找到 KEYS 栅格（无法与卷内答案比对）")
    return fails


# ---------------------------------------------------------------- 段落切分（extract_pdf 移植）
def _passage_join_english(chunks: list[str]) -> str:
    s = " ".join(chunks)
    return re.sub(r"\s+([.,;:!?])", r"\1", re.sub(r"\s{2,}", " ", s)).strip()


def split_passages(paper_text: str) -> tuple[dict[str, Any], list[str]]:
    """paper.txt → passages（写作题干/选词正文/匹配段落/仔细阅读原文/翻译原文）。"""
    raw_lines = paper_text.splitlines()
    lines = [(i, s) for i, (s) in enumerate(
        [ln.strip() for ln in raw_lines], 1) if s and not PAGE_RE.fullmatch(s)]
    only = [ln for _, ln in lines]
    warns: list[str] = []
    p: dict[str, Any] = {}

    def find_idx(seq: list[str], pattern: str, start: int = 0) -> int | None:
        for i, ln in enumerate(seq):
            if i < start:
                continue
            if re.search(pattern, ln):
                return i
        return None

    def raw_between(g0: int, g1: int) -> list[str]:
        a = lines[g0][0] if 0 <= g0 < len(lines) else len(raw_lines)
        b = lines[g1][0] if 0 <= g1 < len(lines) else len(raw_lines)
        return raw_lines[a:b] if b > a else []

    head = " ".join(only[:3])
    m_lvl = re.search(r"(四级|六级)", head)
    m_ym = re.search(r"(\d{4})\s*年\s*(\d+)\s*月", head)
    m_set = re.search(r"第(.{1,2})套", head)
    if m_lvl and m_ym and m_set:
        p["level"] = "CET4" if m_lvl.group(1) == "四级" else "CET6"
        p["title"] = "%s年%s月%s第%s套·仿真刷题" % (m_ym.group(1), m_ym.group(2), m_lvl.group(1), m_set.group(1))
    else:
        p["level"], p["title"] = "", ""
        warns.append("title/level 无法从首页标题推断")

    i_part1 = find_idx(only, r"^Part\s+I\b")
    i_part2 = find_idx(only, r"^Part\s+II\b", (i_part1 + 1) if i_part1 is not None else 0)
    i_dir1 = find_idx(only, r"^Directions?:", (i_part1 + 1) if i_part1 is not None else 0)
    if i_part1 is not None and i_part2 is not None and i_dir1 is not None and i_dir1 < i_part2:
        wp = _passage_join_english(only[i_dir1:i_part2])
        wp = re.sub(r"^Directions?:\s*", "", wp)
        p["writingPrompt"] = wp
    else:
        p["writingPrompt"] = ""
        warns.append("写作题干未定位（Part I/II/Directions 锚点缺失）")

    i_part3 = find_idx(only, r"^Part\s+III\b")
    base = i_part3 + 1 if i_part3 is not None else 0
    i_sa = find_idx(only, r"^Section\s+A\b", base)
    i_sb = find_idx(only, r"^Section\s+B\b", (i_sa + 1) if i_sa is not None else base)
    i_sc = find_idx(only, r"^Section\s+C\b", (i_sb + 1) if i_sb is not None else base)
    i_part4 = find_idx(only, r"Part\s+IV\b", base)

    p["cloze"] = {"article": ""}
    if i_sa is not None and i_sb is not None:
        seg = only[i_sa + 1 : i_sb]
        end_dir = None
        for j, ln in enumerate(seg):
            if re.search(r"more than once\.?$", ln):
                end_dir = j
                break
        bank_first = None
        for j, ln in enumerate(seg):
            if re.match(r"^[A-O][\)\.]\s+\S", ln):
                bank_first = j
                break
        if end_dir is not None and bank_first is not None and bank_first > end_dir + 1:
            art = _passage_join_english(seg[end_dir + 1 : bank_first])
            art = re.sub(r"_{1,}\s*(\d+)\s*_{1,}", r"[[\1]]", art)
            marks = re.findall(r"\[\[(\d+)\]\]", art)
            if marks != [str(x) for x in range(26, 36)]:
                warns.append("选词正文空格标记不完整（应含 [[26]]..[[35]]）：%s" % marks[:12])
            p["cloze"]["article"] = art
            cloze_raw = raw_between(i_sa + 1 + end_dir + 1, i_sa + 1 + bank_first)
            cloze_paras, _single = paragraphs_from_lines(cloze_raw)
            cloze_paras = [re.sub(r"_{1,}\s*(\d+)\s*_{1,}", r"[[\1]]", _passage_join_english([x])) for x in cloze_paras]
            if cloze_paras:
                p["cloze"]["paragraphs"] = cloze_paras
        else:
            warns.append("选词正文未定位（Directions 尾句/词库行锚点缺失）")

    p["match"] = {"paragraphs": []}
    if i_sb is not None and i_sc is not None:
        seg = only[i_sb + 1 : i_sc]
        paras: list[str] = []
        cur_letter = None
        cur: list[str] = []
        for ln in seg:
            if STMT_RE.match(ln):
                break
            m = re.match(r"^([A-N][\)\.])\s*(.+)$", ln)
            if m:
                if cur_letter:
                    paras.append("%s %s" % (cur_letter, _passage_join_english(cur)))
                cur_letter, cur = m.group(1)[0] + ")", [m.group(2)]
            elif cur_letter:
                cur.append(ln)
        if cur_letter:
            paras.append("%s %s" % (cur_letter, _passage_join_english(cur)))
        p["match"]["paragraphs"] = paras
        if len(paras) < 10:
            warns.append("匹配段落数不足（%d < 10）" % len(paras))

    p["rc"] = []
    if i_sc is not None and i_part4 is not None:
        seg = only[i_sc + 1 : i_part4]
        rbase = i_sc + 1
        for label, qno in (("Passage One", 46), ("Passage Two", 51)):
            i_lab = find_idx(seg, r"^%s\b" % re.escape(label))
            if i_lab is None:
                p["rc"].append({"label": label, "range": "", "text": ""})
                warns.append("%s 未定位" % label)
                continue
            i_q = find_idx(seg, r"Questions\s+(\d+)\s+to\s+(\d+)", i_lab)
            rng = ""
            if i_q is not None:
                m = re.search(r"Questions\s+(\d+)\s+to\s+(\d+)", seg[i_q])
                if m:
                    rng = "%s-%s" % (m.group(1), m.group(2))
            first_q = find_idx(seg, r"^%d[.、]\s" % qno, (i_q + 1) if i_q is not None else i_lab)
            end = first_q if first_q is not None else len(seg)
            b0 = (i_q + 1) if i_q is not None else i_lab + 1
            text = _passage_join_english(seg[b0:end])
            paras2, single = paragraphs_from_lines(raw_between(rbase + b0, rbase + end))
            if not paras2:
                paras2 = [text] if text else []
                single = True
            p["rc"].append({"label": label, "range": rng, "text": text,
                            "paragraphs": paras2, "singlePara": single})
            if not (text and rng):
                warns.append("%s 正文或题号范围未定位" % label)

    p["translation"] = ""
    i_keys = find_idx(only, r"^KEYS\s*:?\s*$")
    end4 = i_keys if i_keys is not None else len(only)
    if i_part4 is not None:
        seg = only[i_part4 + 1 : end4]
        dir4 = find_idx(seg, r"^Directions?:")
        zh = [ln for ln in (seg[dir4 + 1 :] if dir4 is not None else seg) if re.search(r"[\u4e00-\u9fff]", ln)]
        if zh:
            p["translation"] = "".join(zh).strip()
        else:
            warns.append("翻译中文段未定位（Part IV 区无中文行）")

    p["audioName"] = ""
    return p, warns


# ---------------------------------------------------------------- 转换器（本仓库新增）
def _cloze_stems(article: str) -> dict[int, str]:
    """从选词正文提取含 [[n]] 的句子作为该空题干。"""
    stems: dict[int, str] = {}
    if not article:
        return stems
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", article) if s.strip()]
    for s in sents:
        for m in re.finditer(r"\[\[(\d+)\]\]", s):
            n = int(m.group(1))
            if 26 <= n <= 35 and n not in stems:
                stems[n] = re.sub(r"\[\[(\d+)\]\]", r"___\1___", s)
    return stems


def to_paper_json(
    data: dict[str, Any],
    passages: dict[str, Any],
    *,
    title: str,
    level: str,
    duration_sec: int,
    audio_name: str = "listening.mp3",
    paper_id: str | None = None,
) -> dict[str, Any]:
    """quiz-data + passages → ``cet-glass-paper/v1``（与 pdf_import.parse_cet_text 输出同构）。"""
    level_cet = "CET-4" if level in ("CET4", "CET-4") else "CET-6"
    answ = data["ANSW"]
    listen = data.get("LISTEN") or []
    has_listening = bool(listen)
    bank = [{"key": k, "text": t} for k, t in data["BANK"]]

    cloze_article = (passages.get("cloze") or {}).get("article") or ""
    cloze_material = re.sub(r"\[\[(\d+)\]\]", lambda m: "___%s___" % m.group(1), cloze_article)
    cloze_stems = _cloze_stems(cloze_article)

    match_paras = (passages.get("match") or {}).get("paragraphs") or []
    match_material = "\n".join(match_paras)
    match_bank = []
    for para in match_paras:
        m = re.match(r"^([A-O])\)\s*(.*)$", para)
        if m:
            match_bank.append({"key": m.group(1), "text": m.group(2)[:80]})

    rc = passages.get("rc") or []
    rc_materials = [r.get("text", "") for r in rc]

    writing_prompt = passages.get("writingPrompt", "")
    translation_prompt = passages.get("translation", "")

    listening_questions = [
        {
            "id": f"L{n}",
            "number": n,
            "type": "single",
            "question": "请根据录音内容选择最佳答案。",
            "options": list(listen[n - 1]),
            "answers": [answ[n - 1]],
            "explanation": "",
        }
        for n in range(1, 26)
    ] if has_listening else []

    sec_a_questions = [
        {
            "id": f"R{n}",
            "number": n,
            "type": "single",
            "question": cloze_stems.get(n, f"请为第 {n} 空选择最合适的单词。"),
            "options": bank,
            "answers": [answ[n - 1]],
            "explanation": "",
        }
        for n in range(26, 36)
    ]
    sec_b_questions = [
        {
            "id": f"R{n}",
            "number": n,
            "type": "single",
            "question": data["MATCH"][n - 36],
            "options": [{"key": k, "text": k} for k in LETTERS],
            "answers": [answ[n - 1]],
            "explanation": "",
        }
        for n in range(36, 46)
    ]
    rc_passages = []
    for idx, (name, q_range) in enumerate((("Passage One", range(46, 51)), ("Passage Two", range(51, 56)))):
        material = rc_materials[idx] if idx < len(rc_materials) else ""
        rc_passages.append(
            {
                "id": f"reading-c-{idx + 1}",
                "title": name,
                "display": "passage",
                "directions": "仔细阅读：阅读左侧原文，回答右侧问题。",
                "material": material,
                "questions": [
                    {
                        "id": f"R{n}",
                        "number": n,
                        "type": "single",
                        "question": data["RC"][n - 46][0],
                        "options": list(data["RC"][n - 46][1]),
                        "answers": [answ[n - 1]],
                        "explanation": "",
                    }
                    for n in q_range
                ],
            }
        )

    return {
        "schema": PAPER_SCHEMA,
        "paper": {
            "id": paper_id or ("paper-" + uid()[:10]),
            "title": title,
            "level": level_cet,
            "duration_sec": duration_sec,
            "source": "imported",
            "audio": audio_name,
            "created_at": now_iso(),
            "has_listening": has_listening,
        },
        "writing": {
            "id": "writing",
            "title": "Part I Writing",
            "directions": writing_prompt,
            "prompt": writing_prompt,
            "word_limit": [120, 180] if level_cet == "CET-4" else [150, 200],
            "reference_answer": "",
            "max_score": 106.5,
        },
        "listening": {
            "id": "listening",
            "title": "Part II Listening Comprehension",
            "audio": audio_name,
            "available": has_listening,
            "note": "" if has_listening else "本卷未提供听力部分。",
            "sections": [
                {
                    "id": "listening",
                    "title": "Listening Comprehension",
                    "questions": listening_questions,
                }
            ],
        },
        "reading": {
            "id": "reading",
            "title": "Part III Reading Comprehension",
            "passages": [
                {
                    "id": "reading-a",
                    "title": "Section A",
                    "display": "word_bank",
                    "directions": "选词填空：从 A-O 选项中为每个空选择最合适的单词。",
                    "material": cloze_material,
                    "bank": bank,
                    "questions": sec_a_questions,
                },
                {
                    "id": "reading-b",
                    "title": "Section B",
                    "display": "paragraph_matching",
                    "directions": "段落匹配：为每句话选择对应的段落字母。",
                    "material": match_material,
                    "bank": match_bank,
                    "questions": sec_b_questions,
                },
                *rc_passages,
            ],
        },
        "translation": {
            "id": "translation",
            "title": "Part IV Translation",
            "directions": "将下面的中文段落翻译成英文。",
            "prompt": translation_prompt,
            "reference_answer": "",
            "max_score": 106.5,
        },
    }


# ---------------------------------------------------------------- 高层封装
def parse_text_to_paper(
    paper_text: str,
    ans_text: str = "",
    *,
    title: str = "",
    level: str = "CET-6",
    duration_sec: int = 125 * 60,
    audio_name: str = "listening.mp3",
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], dict[str, Any]]:
    """paper.txt → (paper JSON | None, gaps, info)。gaps 非空即返回 None（不猜测）。"""
    level_norm = "CET6" if level in ("CET-6", "CET6") else "CET4"
    data, gaps, stats = build_quiz_data(paper_text, ans_text, level_norm, title or None)

    # meta 缺口在调用方已显式给出标题/级别时视为已补齐
    if title and level:
        gaps = [g for g in gaps if g.get("type") != "meta"]
    if data is None:
        return None, gaps, {"engine": ENGINE_NAME, "stats": stats, "warns": []}

    fails = check_quiz_data(data, paper_text)
    if fails:
        gaps = gaps + [{"type": "check", "no": 0, "line": 0, "reason": f} for f in fails]
        return None, gaps, {"engine": ENGINE_NAME, "stats": stats, "warns": []}

    passages, warns = split_passages(paper_text)
    paper = to_paper_json(
        data, passages,
        title=title or stats.get("title") or "",
        level=level_norm,
        duration_sec=duration_sec,
        audio_name=audio_name,
    )
    info = {"engine": ENGINE_NAME, "stats": stats, "warns": warns}
    return paper, [], info


def parse_pdf_to_paper(
    pdf_path: Path,
    *,
    answer_pdf: Path | None = None,
    answer_text: str = "",
    title: str = "",
    level: str = "CET-6",
    duration_sec: int = 125 * 60,
    audio_name: str = "listening.mp3",
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], dict[str, Any]]:
    """PDF → (paper JSON | None, gaps, info)。三级提取；gaps 非空回退旧链路。"""
    pdf_path = Path(pdf_path)
    body, stats, engine = process_pdf(pdf_path)
    if body is None:
        gaps = [{"type": "extract", "no": 0, "line": 0,
                 "reason": "PDF 无可用文本层（pdftotext/PyMuPDF/pypdf 均失败），疑似扫描件"}]
        return None, gaps, {"engine": engine, "stats": {}, "warns": []}
    ans_text = answer_text
    if answer_pdf and Path(answer_pdf).exists():
        ans_body, _st, _e = process_pdf(Path(answer_pdf))
        if ans_body:
            ans_text = ans_body
    paper, gaps, info = parse_text_to_paper(
        body, ans_text,
        title=title, level=level, duration_sec=duration_sec, audio_name=audio_name,
    )
    info["extract"] = stats
    return paper, gaps, info


def _norm_level(value: str) -> str:
    v = (value or "").upper().replace("-", "")
    return v if v in ("CET4", "CET6") else ""


def main(argv: list[str] | None = None) -> int:
    """命令行自检入口：python -m cetapp.rules_engine --paper <pdf|txt> ..."""
    ap = argparse.ArgumentParser(description="规则引擎：PDF/txt → cet-glass-paper/v1")
    ap.add_argument("--paper", required=True, help="试卷 PDF 或 paper.txt")
    ap.add_argument("--answer", help="答案 PDF 或文本")
    ap.add_argument("--level", default=None, help="CET-4 / CET-6")
    ap.add_argument("--title", default=None)
    ap.add_argument("--duration", type=int, default=None, help="考试时长（分钟）")
    ap.add_argument("--audio", default=None, help="听力音频文件名")
    ap.add_argument("--out", default=None, help="输出 paper.json 路径（默认 .temp/rules-engine-paper.json）")
    args = ap.parse_args(argv)

    path = Path(args.paper)
    level = _norm_level(args.level or "") or ("CET-6" if path.suffix.lower() != ".txt" else "CET-6")
    duration = (args.duration or 130 if level == "CET6" else 125) * 60
    if path.suffix.lower() == ".txt":
        paper_text = path.read_text(encoding="utf-8-sig")
        ans_text = Path(args.answer).read_text(encoding="utf-8-sig") if args.answer else ""
        paper, gaps, info = parse_text_to_paper(
            paper_text, ans_text,
            title=args.title or "", level=level, duration_sec=duration,
            audio_name=args.audio or "listening.mp3",
        )
    else:
        paper, gaps, info = parse_pdf_to_paper(
            path, answer_pdf=Path(args.answer) if args.answer else None,
            title=args.title or "", level=level, duration_sec=duration,
            audio_name=args.audio or "listening.mp3",
        )
    if paper is None:
        print("FAIL 规则引擎存在 %d 个缺口（回退旧链路）：" % len(gaps))
        for g in gaps[:20]:
            print("  gap[%s] 题%s 行%s：%s" % (g.get("type"), g.get("no"), g.get("line"), g.get("reason")))
        return 1
    out = Path(args.out or ".temp/rules-engine-paper.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(paper, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = paper["paper"]
    n_listen = len(paper["listening"]["sections"][0]["questions"])
    n_read = sum(len(p["questions"]) for p in paper["reading"]["passages"])
    print("PASS %s（%s · 听力 %d 题 · 阅读 %d 题）-> %s" % (
        meta["title"], meta["level"], n_listen, n_read, out))
    for w in info.get("warns", []):
        print("  WARN: %s" % w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
