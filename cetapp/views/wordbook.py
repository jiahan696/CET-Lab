from __future__ import annotations

import os
import traceback
from typing import TYPE_CHECKING

import flet as ft

from ..theme import (
    BLUSH,
    DANGER,
    DANGER_BG,
    FAINT,
    INDIGO,
    INDIGO_LIGHT,
    INK,
    INK_SOFT,
    LINE,
    LINE_SOFT,
    MINT,
    MUTED,
    SAND,
    SKY,
    SUCCESS,
    SUCCESS_BG,
    TEAL,
    TEAL_DARK,
    TEAL_LIGHT,
    WARNING,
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
    text_action,
)  # noqa: E501 — theme imports
from .. import vocab
from ..utils import full_date, short_date

if TYPE_CHECKING:
    from ..app import CETApp


class WordbookView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.store = app.store

    def build(self) -> ft.Control:
        words = self.store.words()
        header = ft.Row(
            [
                ft.Column(
                    [
                        eyebrow("WORD DESK · 单词本"),
                        heading("单词本", size=27),
                        body("阅读时划词，AI 翻译后一键收藏；在这里集中复习。", size=12.5),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Column(
                    [
                        pill(f"{len(words)} 个词条", icon=ft.Icons.MENU_BOOK_ROUNDED, bg=TEAL_LIGHT, fg=TEAL_DARK),
                        self._vocab_export_menu(),
                        action_button(
                            "导出 PDF",
                            icon=ft.Icons.PICTURE_AS_PDF_ROUNDED,
                            variant="secondary",
                            height=36,
                            font_size=11.5,
                            on_click=self._export_pdf,
                        ),
                        action_button(
                            "清空全部",
                            icon=ft.Icons.DELETE_SWEEP_ROUNDED,
                            variant="danger",
                            height=36,
                            font_size=11.5,
                            on_click=self._confirm_clear,
                        ),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                )
                if words
                else ft.Column(
                    [
                        pill("0 个词条", icon=ft.Icons.MENU_BOOK_ROUNDED, bg=SKY, fg=INDIGO),
                        self._vocab_export_menu(),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                ),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
        )
        if not words:
            content = glass_card(
                empty_state(
                    "单词本还是空的",
                    "在模考阅读、翻译原文或刷题材料中选中英文，AI 翻译面板里可以加入单词本。",
                    icon=ft.Icons.MENU_BOOK_ROUNDED,
                    action=ft.Row(
                        [
                            action_button(
                                "去刷题",
                                icon=ft.Icons.EDIT_NOTE_ROUNDED,
                                on_click=lambda: self.app.navigate("practice"),
                            ),
                            action_button(
                                "AI 设置",
                                variant="secondary",
                                icon=ft.Icons.INFO_OUTLINE_ROUNDED,
                                on_click=self.app.show_ai_settings,
                            ),
                        ],
                        spacing=10,
                        scroll=ft.ScrollMode.AUTO,
                    ),
                ),
                padding=16,
            )
        else:
            content = ft.Column([self._card(word) for word in words], spacing=12)
        return ft.Column([header, self._summary(words), content], spacing=16)

    def _summary(self, words: list[dict]) -> ft.Control:
        sources = len({w.get("source", "") for w in words if w.get("source")})
        latest = words[0].get("added_at", "") if words else ""
        cells = [
            self._stat("词条总数", str(len(words)), TEAL, TEAL_LIGHT, ft.Icons.MENU_BOOK_ROUNDED),
            self._stat("来源试卷", str(sources) if sources else "—", INDIGO, INDIGO_LIGHT, ft.Icons.ARTICLE_ROUNDED),
            self._stat("最近添加", short_date(latest) if latest else "—", WARNING, SAND, ft.Icons.SCHEDULE_ROUNDED),
        ]
        return ft.ResponsiveRow(cells, spacing=14, run_spacing=14)

    def _stat(self, label: str, value: str, color: str, tint: str, icon: ft.IconData) -> ft.Control:
        return glass_card(
            ft.Row(
                [
                    icon_box(icon, color=color, bg=tint, size=38, icon_size=18, radius=12),
                    ft.Column(
                        [
                            ft.Text(value, size=20, weight=ft.FontWeight.W_700, color=INK, no_wrap=True),
                            ft.Text(label, size=11.5, color=FAINT, no_wrap=True),
                        ],
                        spacing=0,
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=15,
            col={"xs": 12, "sm": 4},
        )

    def _card(self, word: dict) -> ft.Control:
        term = word.get("term", "")
        translation = word.get("translation", "")
        meta = " ".join(
            x for x in [word.get("part_of_speech", ""), word.get("phonetic", "")] if x
        )
        context = word.get("context", "")
        source = word.get("source", "")
        return glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(ft.Icons.TRANSLATE_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=40, icon_size=18, radius=13),
                            ft.Column(
                                [
                                    ft.Text(term, size=18, weight=ft.FontWeight.W_700, color=INK, selectable=True),
                                    *([ft.Text(meta, size=11, color=FAINT)] if meta else []),
                                ],
                                spacing=1,
                                expand=True,
                            ),
                            ft.Column(
                                [
                                    ft.Text(short_date(word.get("added_at", "")), size=11.5, color=FAINT),
                                    ft.Text(f"查询 {word.get('lookup_count', 1)} 次", size=11, color=FAINT),
                                ],
                                spacing=0,
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                            ),
                        ],
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    ft.Text(translation, size=13, color=INK_SOFT, selectable=True, style=ft.TextStyle(height=1.6)),
                    *(
                        [
                            frosted_panel(
                                ft.Text(
                                    f"原文：{context[:220]}",
                                    size=11.5,
                                    color=MUTED,
                                    max_lines=2,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    selectable=True,
                                ),
                                padding=10,
                                fill=0.38,
                            )
                        ]
                        if context
                        else []
                    ),
                    *(
                        [
                            ft.Text(
                                f"例句：{word.get('example')}",
                                size=11.5,
                                color=INK_SOFT,
                                selectable=True,
                            )
                        ]
                        if word.get("example")
                        else []
                    ),
                    divider(),
                    ft.Row(
                        [
                            ft.Text(f"来源：{source or '划词翻译'}", size=11.5, color=FAINT, expand=True),
                            text_action(
                                "移除",
                                lambda w=word: self._remove(w),
                                icon=ft.Icons.CLOSE_ROUNDED,
                                color=FAINT,
                                size=11.5,
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=10,
            ),
            padding=17,
        )

    def _vocab_export_menu(self) -> ft.Control:
        """v1.4.0：内置词库导出菜单（四级/六级全量 · 高频优先 1500）。

        Flet 1.0.5 的 PopupMenuItem 用 content（str/Control）与 icon；不支持
        child/text 关键字。"""
        stats = vocab.stats()

        def menu_item(label: str, level: str, top: int | None, count: int) -> ft.PopupMenuItem:
            return ft.PopupMenuItem(
                content=f"{label}（{count} 词）",
                icon=ft.Icons.CLOUD_DOWNLOAD_ROUNDED if top is None else ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED,
                on_click=lambda _e, lv=level, t=top, lb=label: self._export_vocab(lv, top=t, label=lb),
            )

        items = [
            ft.PopupMenuItem(
                content=ft.Text("导出内置词库（CSV）", size=11, weight=ft.FontWeight.W_700, color=FAINT),
                height=30,
                disabled=True,
            ),
            menu_item("导出所有四级单词", "CET4", None, stats["CET4_total"]),
            menu_item("导出所有六级单词", "CET6", None, stats["CET6_total"]),
            menu_item(
                "导出四级高频词 1500",
                "CET4",
                1500,
                min(stats["CET4_total"], 1500),
            ),
            menu_item(
                "导出六级高频词 1500",
                "CET6",
                1500,
                min(stats["CET6_total"], 1500),
            ),
        ]
        return ft.PopupMenuButton(
            items=items,
            tooltip="导出内置四六级词库",
            content=action_button(
                "词库导出",
                icon=ft.Icons.DOWNLOAD_ROUNDED,
                variant="secondary",
                height=36,
                font_size=11.5,
            ),
        )

    def _export_vocab(self, level: str, *, top: int | None, label: str) -> None:
        """导出词库 CSV 到 <数据目录>/exports/ 并打开。高频优先取前 top 个。"""
        try:
            path = vocab.export_csv(self.store.path.parent, level, top=top)
        except Exception as exc:
            traceback.print_exc()
            self.app.notify(f"词库导出失败：{exc}", "error")
            return
        if path is None:
            self.app.notify("词库导出失败：词库文件缺失。", "error")
            return
        rows = len(vocab.top_frequency(level, top)) if top else len(vocab.entries(level))
        extra = "（高频优先取足 1500）" if top else ""
        self.app.notify(f"{label}完成{extra}：{rows} 词 → {path.parent.name}/{path.name}", "success")
        try:
            os.startfile(str(path))  # noqa: S606
        except OSError:
            pass

    def _export_pdf(self, _e=None) -> None:
        """v1.3.0：单词本导出为 PDF（本地渲染）。"""
        words = self.store.words()
        if not words:
            self.app.notify("单词本是空的，没有可导出的内容。", "warning")
            return
        try:
            from ..pdf_export import export_wordbook

            path = export_wordbook(self.store.path.parent, words)
        except Exception as exc:
            traceback.print_exc()
            self.app.notify(f"PDF 导出失败：{exc}", "error")
            return
        if path is None:
            self.app.notify("PDF 导出失败：未找到可用的中文字体。", "error")
            return
        self.app.notify(f"已导出 PDF（{len(words)} 词）：{path.name}", "success")
        try:
            os.startfile(str(path))  # noqa: S606
        except OSError:
            pass

    def _bin_one(self, word_id: str, term: str) -> None:
        """v1.3.0：词条移除 → 优先软删除进回收站。"""
        payload = dict(self.store.data.get("wordbook", {}).get(word_id) or {})
        enabled = bool(self.store.settings_get("recycle_enabled", True))
        if enabled and payload:
            try:
                from ..recycle import put as bin_put

                bin_put(
                    self.store.path.parent,
                    kind="word",
                    item_id=word_id,
                    title=term or word_id,
                    payload=payload,
                )
            except Exception:
                traceback.print_exc()
            self.store.remove_word(word_id)
            self.app.notify("已移入回收站，可在「设置」里恢复。", "success")
        else:
            self.store.remove_word(word_id)
            self.app.notify("已从单词本移除。", "success")

    def _remove(self, word: dict) -> None:
        self._bin_one(word.get("id", ""), str(word.get("term", "")))
        self.app.render()

    def _confirm_clear(self) -> None:
        def clear() -> None:
            enabled = bool(self.store.settings_get("recycle_enabled", True))
            if enabled:
                try:
                    from ..recycle import put as bin_put

                    for word_id, payload in list((self.store.data.get("wordbook", {}) or {}).items()):
                        payload = dict(payload or {})
                        bin_put(
                            self.store.path.parent,
                            kind="word",
                            item_id=str(word_id),
                            title=str(payload.get("term", word_id))[:40],
                            payload=payload,
                        )
                except Exception:
                    traceback.print_exc()
            self.store.clear_words()
            self.app.render()
            if enabled:
                self.app.notify("单词本已清空：全部词条已移入回收站。", "success")
            else:
                self.app.notify("单词本已清空。", "success")

        self.app.confirm(
            "清空单词本？",
            "所有已收藏的单词将移入回收站（或直接删除，若已在设置中关闭回收站）。",
            confirm_label="全部清空",
            danger=True,
            on_confirm=clear,
        )
