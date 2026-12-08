"""views/dictionary.py — 查词（v1.4.0）。

内置四六级词库离线查词（assets/vocab/*.csv，CET4 1842 / CET6 1350）：
* 输入即联想（前缀匹配），回车或点搜索出词条卡；
* AI 可用时一键「AI 例句与派生词」（外部 AI，未配置置灰）；
* 词条一键加入单词本（带上词库的音标/词性/释义）。
"""
from __future__ import annotations

import traceback
from typing import TYPE_CHECKING, Any

import flet as ft

from .. import vocab
from ..theme import (
    FAINT,
    INDIGO,
    INDIGO_LIGHT,
    INK,
    INK_SOFT,
    LINE,
    MINT,
    MUTED,
    SKY,
    SUCCESS,
    SUCCESS_BG,
    TEAL,
    TEAL_DARK,
    TEAL_LIGHT,
    WARNING,
    WARNING_BG,
    WHITE,
    action_button,
    body,
    divider,
    empty_state,
    eyebrow,
    frosted_panel,
    glass_card,
    heading,
    icon_box,
    pill,
)

if TYPE_CHECKING:
    from ..app import CETApp

FREQ_STYLE = {
    "高频": (WARNING, WARNING_BG),
    "中频": (INDIGO, INDIGO_LIGHT),
    "低频": (MUTED, SKY),
    "大纲": (TEAL, TEAL_LIGHT),
}


class DictionaryView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.store = app.store
        self.query = ""
        self.entry: vocab.WordEntry | None = None
        self.ai_details: dict[str, Any] | None = None
        self._ai_busy = False

    # --------------------------------------------------------------- render
    def build(self) -> ft.Control:
        stats = vocab.stats()
        header = ft.Row(
            [
                ft.Column(
                    [
                        eyebrow("DICTIONARY · 查词"),
                        heading("四六级词库查询", size=25),
                        body(f"离线内置四级 {stats['CET4_total']} 词 · 六级 {stats['CET6_total']} 词，AI 可加例句与派生词。", size=12),
                    ],
                    spacing=0,
                    expand=True,
                ),
                pill("离线词库", icon=ft.Icons.OFFLINE_BOLT_ROUNDED, bg=TEAL_LIGHT, fg=TEAL_DARK),
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        search_card = glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(ft.Icons.SEARCH_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=38, icon_size=18, radius=12),
                            self._search_field(),
                        ],
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._suggest_area(),
                ],
                spacing=10,
            ),
            padding=16,
        )
        content: ft.Control
        if self.entry is not None:
            content = self._entry_card()
        else:
            content = glass_card(
                empty_state(
                    "查一个四六级单词",
                    "输入英文单词（支持前缀联想），词条含音标、词性、释义、词根词缀与主题；AI 可生成例句和派生词。",
                    icon=ft.Icons.MENU_BOOK_ROUNDED,
                ),
                padding=16,
            )
        return ft.Column([header, search_card, content], spacing=16)

    def _search_field(self) -> ft.TextField:
        return ft.TextField(
            value=self.query,
            hint_text="输入单词，如 abandon",
            border_radius=12,
            filled=True,
            bgcolor=ft.Colors.with_opacity(0.46, WHITE),
            border_color="#D8E4EE",
            focused_border_color=TEAL,
            color=INK,
            text_size=13,
            expand=True,
            autofocus=True,
            on_change=lambda e: self._on_query(e.control.value or ""),
            on_submit=lambda _e: self._lookup_now(),
        )

    def _suggest_area(self) -> ft.Control:
        if not self.query.strip() or self.entry is not None:
            return ft.Container(height=0)
        hits = vocab.prefix_search(self.query, limit=12)
        if not hits:
            return ft.Container(height=0)
        row_items: list[ft.Control] = []
        for e in hits[:12]:
            row_items.append(
                ft.Container(
                    content=ft.Text(e.term, size=12, color=INK_SOFT, weight=ft.FontWeight.W_600),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    bgcolor=ft.Colors.with_opacity(0.5, TEAL_LIGHT),
                    border_radius=999,
                    ink=True,
                    on_click=lambda _e, t=e.term: self._on_query(t),
                )
            )
        return ft.Row(row_items, spacing=7, wrap=True, run_spacing=7)

    # --------------------------------------------------------------- lookup
    def _on_query(self, value: str) -> None:
        self.query = value
        if value.strip() and vocab.lookup(value) is not None:
            # 输入完整命中：直接出词条（不打断继续输入）
            self.entry = vocab.lookup(value)
            self.ai_details = None
        elif not value.strip():
            self.entry = None
            self.ai_details = None
        self.app.render()

    def _lookup_now(self) -> None:
        term = self.query.strip()
        if not term:
            return
        self.entry = vocab.lookup(term)
        self.ai_details = None
        if self.entry is None:
            self.app.notify(f"词库中未收录「{term}」；可配置外部 AI 后用划词翻译查看。", "warning")
        self.app.render()

    # --------------------------------------------------------------- entry
    def _entry_card(self) -> ft.Control:
        e = self.entry
        assert e is not None
        freq_color, freq_bg = FREQ_STYLE.get(e.freq, (INDIGO, INDIGO_LIGHT))
        in_book = str(e.term.lower()) in {
            str(w.get("id", "")).lower() for w in self.store.words()
        }

        def add_to_book(_ev=None) -> None:
            self.store.add_word(
                e.term,
                e.translation,
                source=f"词库查询 · {e.level}",
                phonetic=e.phonetic,
                part_of_speech=e.pos,
            )
            self.app.notify(f"已加入单词本：{e.term}", "success")
            self.app.render()

        parts: list[ft.Control] = [
            ft.Row(
                [
                    icon_box(ft.Icons.MENU_BOOK_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=42, icon_size=19, radius=13),
                    ft.Column(
                        [
                            ft.Text(e.term, size=24, weight=ft.FontWeight.W_800, color=INK, selectable=True),
                            ft.Text(
                                " ".join(x for x in [e.pos, e.phonetic] if x) or "—",
                                size=11.5,
                                color=FAINT,
                                selectable=True,
                            ),
                        ],
                        spacing=1,
                        expand=True,
                    ),
                    pill(f"{e.freq or '未分级'}", bg=freq_bg, fg=freq_color, size=11),
                    pill(e.level, bg=SKY, fg=INDIGO, size=11),
                ],
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            frosted_panel(
                ft.Text(e.translation or "—", size=15, color=INK, selectable=True, style=ft.TextStyle(height=1.6)),
                padding=14,
                fill=0.48,
            ),
        ]
        meta_row: list[ft.Control] = []
        if e.root:
            meta_row.append(pill(f"词根：{e.root}", bg=INDIGO_LIGHT, fg=INDIGO, size=11))
        if e.theme:
            meta_row.append(pill(f"主题：{e.theme}", bg=MINT, fg=SUCCESS, size=11))
        if meta_row:
            parts.append(ft.Row(meta_row, spacing=7, wrap=True, run_spacing=7))

        parts.append(divider())
        parts.append(
            ft.Row(
                [
                    action_button(
                        ("已在单词本" if in_book else "加入单词本"),
                        icon=ft.Icons.BOOKMARK_ADD_ROUNDED,
                        height=36,
                        font_size=11.5,
                        on_click=None if in_book else add_to_book,
                    ),
                    action_button(
                        "AI 例句与派生词"
                        + ("" if self.app.ai.available else "（未配置 AI）"),
                        icon=ft.Icons.AUTO_AWESOME_ROUNDED,
                        variant="secondary" if self.app.ai.available else "ghost",
                        height=36,
                        font_size=11.5,
                        on_click=self._gen_ai_details if self.app.ai.available else self._notify_ai_missing,
                    ),
                    ft.Container(expand=True),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        if self.ai_details:
            parts.append(self._ai_details_block())
        return glass_card(ft.Column(parts, spacing=12), padding=18)

    def _ai_details_block(self) -> ft.Control:
        d = self.ai_details or {}
        rows: list[ft.Control] = []
        if d.get("example_en") or d.get("example_cn"):
            rows.append(
                frosted_panel(
                    ft.Column(
                        [
                            ft.Text("例句（AI 生成）", size=11, weight=ft.FontWeight.W_700, color=TEAL_DARK),
                            ft.Text(
                                d.get("example_en", ""),
                                size=12.5,
                                color=INK,
                                selectable=True,
                                style=ft.TextStyle(height=1.6),
                            ),
                            *([ft.Text(d.get("example_cn", ""), size=11.5, color=MUTED, selectable=True)] if d.get("example_cn") else []),
                        ],
                        spacing=6,
                    ),
                    padding=12,
                    fill=0.42,
                )
            )
        derivs = d.get("derivatives") or []
        if derivs:
            chips: list[ft.Control] = []
            for dv in derivs[:6]:
                label = f"{dv.get('word', '')} {dv.get('pos', '')} {dv.get('meaning', '')}".strip()
                if not label:
                    continue
                chips.append(
                    ft.Container(
                        content=ft.Text(label, size=11, color=INK_SOFT),
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                        bgcolor=ft.Colors.with_opacity(0.5, INDIGO_LIGHT),
                        border_radius=10,
                    )
                )
            rows.append(
                ft.Column(
                    [
                        ft.Text("派生词族（AI 生成）", size=11, weight=ft.FontWeight.W_700, color=TEAL_DARK),
                        ft.Row(chips, spacing=7, wrap=True, run_spacing=7),
                    ],
                    spacing=7,
                )
            )
        if not rows:
            rows.append(
                ft.Text("AI 未返回可用内容，可重试。", size=11.5, color=MUTED)
            )
        return ft.Column([divider(), *rows], spacing=10)

    # --------------------------------------------------------------- AI
    def _notify_ai_missing(self, _e=None) -> None:
        self.app.notify("外部 AI 未配置：先到「AI 设置」填写 API 并启用，再生成例句与派生词。", "warning")
        self.app.show_ai_settings()

    def _gen_ai_details(self, _e=None) -> None:
        if self._ai_busy or self.entry is None:
            return
        assert self.app.ai.available
        self._ai_busy = True
        self.app.notify("AI 正在生成例句与派生词…", "info")

        async def run() -> None:
            try:
                data = await self.app.ai.word_details(
                    self.entry.term,
                    translation=self.entry.translation,
                    pos=self.entry.pos,
                    level=self.entry.level,
                )
            except Exception as exc:
                traceback.print_exc()
                self._ai_busy = False
                self.app.notify(f"AI 生成失败：{exc}", "error")
                return
            self._ai_busy = False
            self.ai_details = data
            self.app.render()

        self.app.page.run_task(run)
