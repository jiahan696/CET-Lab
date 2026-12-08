"""ai_notes.py — 外部配置 AI 直接生成学习报告（v1.4.0）。

与 TeleAgent 报告桥（skill_bridge.write_note_task）平行的本地实现：
用户在通道选择框选「外部配置 AI」时，由 exe 内置 AI 直接生成
试卷解析 / 错题归纳 Markdown，写入 ``<data_dir>/notes/``（与技能桥
产物同构，报告中心统一渲染），不落 ai_bridge、不唤醒客户端。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .ai_agent import AIAgentClient
from .notes import save_note
from .utils import uid


def _paper_digest(paper: dict[str, Any]) -> str:
    """试卷内容摘录：题目 + 选项 + 答案（正文截断，控制 prompt 长度）。"""
    chunks: list[str] = []
    writing = paper.get("writing", {})
    if writing.get("prompt"):
        chunks.append(f"【写作】{writing['prompt'][:500]}")
    listening = paper.get("listening", {})
    for section in listening.get("sections", []):
        for q in section.get("questions", []):
            opts = " / ".join(str(o) for o in q.get("options", [])[:4])
            chunks.append(
                f"[听力 L{q.get('number')}] {q.get('question', '')[:120]} 选项：{opts[:200]} 答案："
                f"{'/'.join(q.get('answers', []))}"
            )
    for passage in paper.get("reading", {}).get("passages", []):
        material = (passage.get("material", "") or "")[:400]
        for q in passage.get("questions", []):
            if isinstance(q.get("options"), list) and q["options"] and isinstance(q["options"][0], str):
                opts = " / ".join(str(o) for o in q["options"][:4])
            else:
                opts = ""
            stem = q.get("question", "")[:150]
            chunks.append(
                f"[阅读 R{q.get('number')} · {passage.get('title', '')}] 材料：{material}… 题干：{stem}"
                f" 选项：{opts[:200]} 答案：{'/'.join(q.get('answers', []))}"
            )
            material = ""  # 同一篇材料只带一次
    translation = paper.get("translation", {})
    if translation.get("prompt"):
        chunks.append(f"【翻译】{translation['prompt'][:500]}")
    return "\n".join(chunks)[:28000]


def _error_digest(rows: list[dict[str, Any]]) -> str:
    chunks: list[str] = []
    for r in rows:
        opts = " / ".join(str(o) for o in (r.get("options") or [])[:4])
        chunks.append(
            f"[{r.get('number', '')} · {r.get('category', '')} · 错{r.get('wrong_count', 1)}次] "
            f"题目：{(r.get('question') or '')[:180]} 选项：{opts[:200]} "
            f"正确答案：{'/'.join(r.get('answers') or [])} 你的答案：{'/'.join(r.get('last_answer') or [])} "
            f"原文：{(r.get('material') or '')[:260]}"
        )
    return "\n".join(chunks)[:28000]


async def generate_analysis_note(
    agent: AIAgentClient,
    data_dir: Path | str,
    paper: dict[str, Any],
) -> dict[str, Any]:
    """整卷解析报告：重难点词汇 / 必考词汇 / 长难句分析（对齐技能侧报告体例）。"""
    meta = paper.get("paper", {})
    digest = _paper_digest(paper)
    prompt = (
        "请为下面这套四六级试卷生成一份中文解析报告（Markdown），供考生复盘。结构要求：\n"
        "## 一、整卷概览（题型分布与难度评价，3-5 句）\n"
        "## 二、必考词汇（10-15 个：单词 · 词性 · 释义 · 记忆点，表格）\n"
        "## 三、长难句分析（挑 3-4 句：原句 · 结构拆解 · 参考译文）\n"
        "## 四、各题型要点（听力/阅读各 Section 的解题要点与陷阱）\n"
        "## 五、备考建议（3-5 条，可执行）\n"
        "只依据试卷内容，不编造未出现的题目。\n\n"
        f"试卷：{meta.get('title', '')}（{meta.get('level', '')}）\n\n{digest}"
    )
    markdown = await agent.chat(
        [
            {"role": "system", "content": "你是四六级资深解析老师，输出结构清晰的 Markdown。"},
            {"role": "user", "content": prompt},
        ],
        max_tokens=8000,
    )
    return save_note(
        data_dir,
        kind="analysis",
        title=f"试卷解析 · {meta.get('title', '')}",
        level=meta.get("level", ""),
        paper={"id": meta.get("id", ""), "title": meta.get("title", "")},
        note_id="note-ai-" + uid()[:10],
        generated_by="外部配置 AI",
        markdown=markdown,
    )


async def generate_error_note(
    agent: AIAgentClient,
    data_dir: Path | str,
    rows: list[dict[str, Any]],
    *,
    level: str = "",
) -> dict[str, Any]:
    """错题归纳报告：错误归因（对齐技能侧 note_type=error 体例）。"""
    digest = _error_digest(rows)
    prompt = (
        "请根据下面的错题记录生成一份中文归纳报告（Markdown）。结构要求：\n"
        "## 一、错题总览（N 题 · 按题型/知识点分布，1-2 句）\n"
        "## 二、错误归因（按词汇不足/定位偏差/语法误判/粗心等分类，逐题归类）\n"
        "## 三、逐一讲解（每题：正确答案 · 解题关键 · 干扰项为什么错）\n"
        "## 四、补救建议（3-5 条针对性任务）\n"
        f"共 {len(rows)} 道错题。\n\n{digest}"
    )
    markdown = await agent.chat(
        [
            {"role": "system", "content": "你是四六级辅导老师，善于归类错误原因，输出 Markdown。"},
            {"role": "user", "content": prompt},
        ],
        max_tokens=8000,
    )
    return save_note(
        data_dir,
        kind="error",
        title=f"错题归纳（{len(rows)} 题）",
        level=level or (rows[0].get("level", "") if rows else ""),
        note_id="note-ai-" + uid()[:10],
        generated_by="外部配置 AI",
        markdown=markdown,
    )
