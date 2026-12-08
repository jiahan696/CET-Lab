from __future__ import annotations

import os
import traceback
from typing import TYPE_CHECKING

import flet as ft

from ..notes import kind_label, list_notes, note_stats
from ..skill_bridge import pending_note_tasks
from ..theme import (
    FAINT,
    INDIGO,
    INDIGO_LIGHT,
    INK,
    INK_SOFT,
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
    glass_card,
    heading,
    icon_box,
    pill,
    text_action,
    DIALOG_BG,
)
from ..utils import full_date

if TYPE_CHECKING:
    from ..app import CETApp

KIND_STYLE = {
    "analysis": (INDIGO, INDIGO_LIGHT, ft.Icons.QUERY_STATS_ROUNDED),
    "error": (TEAL, TEAL_LIGHT, ft.Icons.BOOKMARK_ROUNDED),
    "vocab": (WARNING, SAND, ft.Icons.MENU_BOOK_ROUNDED),
    "listening": (SUCCESS, SUCCESS_BG, ft.Icons.HEADPHONES_ROUNDED),
}
KIND_PENDING_LABEL = {"analysis": "试卷解析", "error": "错题归纳"}


class NotesView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.store = app.store

    @property
    def _data_dir(self):
        return self.store.path.parent

    def build(self) -> ft.Control:
        notes = list_notes(self._data_dir)
        pending = pending_note_tasks(self._data_dir)
        header = ft.Row(
            [
                ft.Column(
                    [
                        eyebrow("STUDY REPORTS · 报告中心"),
                        heading("报告中心", size=27),
                        body("TeleAgent 生成的试卷解析、错题归纳等报告在这里阅读。", size=12.5),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Column(
                    [
                        pill(
                            f"{len(notes)} 份报告",
                            icon=ft.Icons.ARTICLE_ROUNDED,
                            bg=TEAL_LIGHT,
                            fg=TEAL_DARK,
                        ),
                        action_button(
                            "刷新",
                            icon=ft.Icons.REFRESH_ROUNDED,
                            variant="secondary",
                            height=36,
                            font_size=11.5,
                            on_click=lambda _e=None: self._refresh(),
                        ),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                )
                if notes
                else pill("0 份报告", icon=ft.Icons.ARTICLE_OUTLINED, bg=SKY, fg=INDIGO),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
        )
        sections = [header, self._summary(notes, pending)]
        if pending:
            sections.append(self._pending_card(pending))
        if not notes:
            content = glass_card(
                empty_state(
                    "还没有报告",
                    "在「错题本」点「错题归纳」，或在「模考」的试卷卡上点「解析」，"
                    "TeleAgent 会自动生成报告，完成后回这里阅读即可。",
                    icon=ft.Icons.ARTICLE_OUTLINED,
                    action=ft.Row(
                        [
                            action_button(
                                "去错题本",
                                icon=ft.Icons.BOOKMARK_ROUNDED,
                                on_click=lambda: self.app.navigate("wrongbook"),
                            ),
                            action_button(
                                "去模考选卷",
                                variant="secondary",
                                icon=ft.Icons.TIMER_ROUNDED,
                                on_click=lambda: self.app.navigate("exam"),
                            ),
                        ],
                        spacing=10,
                        scroll=ft.ScrollMode.AUTO,
                    ),
                ),
                padding=16,
            )
            sections.append(content)
        else:
            kinds = {note["kind"] for note in notes}
            sections.append(
                ft.Row(
                    [
                        pill(
                            f"{kind_label(k)} {sum(1 for n in notes if n['kind'] == k)}",
                            bg=KIND_STYLE.get(k, (TEAL, TEAL_LIGHT))[1],
                            fg=KIND_STYLE.get(k, (TEAL, TEAL_LIGHT))[0],
                            size=11,
                        )
                        for k in sorted(kinds, key=lambda x: x in KIND_STYLE, reverse=True)
                    ],
                    spacing=6,
                    wrap=True,
                    run_spacing=6,
                )
            )
            sections.append(ft.Column([self._card(note) for note in notes], spacing=12))
        return ft.Column(sections, spacing=16)

    # ------------------------------------------------------------- summary
    def _summary(self, notes: list[dict], pending: list[dict]) -> ft.Control:
        stats = note_stats(self._data_dir)
        latest = full_date(notes[0]["created_at"]) if notes else "—"
        cells = [
            self._stat("报告总数", str(stats["total"]), TEAL, TEAL_LIGHT, ft.Icons.ARTICLE_ROUNDED),
            self._stat("最近生成", latest if notes else "—", INDIGO, INDIGO_LIGHT, ft.Icons.SCHEDULE_ROUNDED),
            self._stat(
                "待处理任务",
                f"{len(pending)} 个",
                WARNING if pending else FAINT,
                SAND if pending else "#F3F0EA",
                ft.Icons.SEND_ROUNDED,
            ),
        ]
        return ft.ResponsiveRow(cells, spacing=14, run_spacing=14)

    def _stat(self, label: str, value: str, color: str, tint: str, icon: ft.IconData) -> ft.Control:
        return glass_card(
            ft.Row(
                [
                    icon_box(icon, color=color, bg=tint, size=38, icon_size=18, radius=12),
                    ft.Column(
                        [
                            ft.Text(value, size=17, weight=ft.FontWeight.W_700, color=INK, no_wrap=True),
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

    def _pending_card(self, pending: list[dict]) -> ft.Control:
        chips = []
        for task in pending[:4]:
            label = KIND_PENDING_LABEL.get(task.get("note_type", ""), "报告")
            chips.append(pill(label, bg=SKY, fg=INK_SOFT, size=11.5))
        if len(pending) > 4:
            chips.append(pill(f"＋{len(pending) - 4}", bg=SKY, fg=INK_SOFT, size=11.5))
        return glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(
                                ft.Icons.SEND_ROUNDED,
                                color=WARNING,
                                bg=SAND,
                                size=32,
                                icon_size=15,
                                radius=10,
                            ),
                            ft.Column(
                                [
                                    ft.Text("报告中：待 TeleAgent 处理", size=11, weight=ft.FontWeight.W_700, color=INK),
                                    body("发送触发语「处理四六级报告任务」后生成，完成回这里阅读。", size=11.5),
                                ],
                                spacing=1,
                                expand=True,
                            ),
                            ft.Row(chips, spacing=6, wrap=True, run_spacing=6),
                        ],
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=8,
            ),
            padding=13,
            radius=18,
            fill=0.58,
        )

    # ---------------------------------------------------------------- cards
    def _card(self, note: dict) -> ft.Control:
        kind = note["kind"]
        color, tint, icon = KIND_STYLE.get(kind, (MINT, "#EDF5F2", ft.Icons.ARTICLE_ROUNDED))
        paper = note.get("paper", {}) or {}
        meta = ft.Row(
            [
                pill(kind_label(kind), bg=tint, fg=color, size=11.5),
                *([pill(note["level"], bg=SKY, fg=INK_SOFT, size=11.5)] if note.get("level") else []),
                *(
                    [pill(str(paper.get("title", ""))[:18], bg="#EEF5F2", fg=SUCCESS, size=11.5)]
                    if paper.get("title")
                    else []
                ),
                ft.Container(expand=True),
                ft.Text(full_date(note.get("created_at", "")), size=11.5, color=FAINT, no_wrap=True),
            ],
            spacing=7,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        excerpt = note["markdown"].strip().splitlines()
        preview = next((line.strip() for line in excerpt if line.strip() and not line.startswith("#")), "")
        if len(preview) > 110:
            preview = preview[:107] + "…"
        return glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(icon, color=color, bg=tint, size=40, icon_size=18, radius=12),
                            ft.Column(
                                [
                                    meta,
                                    ft.Text(
                                        note["title"],
                                        size=15,
                                        weight=ft.FontWeight.W_600,
                                        color=INK,
                                        max_lines=2,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                                spacing=6,
                                expand=True,
                            ),
                        ],
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    *(
                        [
                            ft.Text(
                                preview,
                                size=11,
                                color=MUTED,
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            )
                        ]
                        if preview
                        else []
                    ),
                    divider(),
                    ft.Row(
                        [
                            ft.Text(
                                note.get("generated_by", "") or "TeleAgent · sjzu-cet-express",
                                size=11.5,
                                color=FAINT,
                                expand=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            text_action(
                                "导出 PDF",
                                lambda n=note: self._export_pdf(n),
                                icon=ft.Icons.PICTURE_AS_PDF_ROUNDED,
                                size=11,
                            ),
                            text_action(
                                "删除",
                                lambda n=note: self._confirm_delete(n),
                                icon=ft.Icons.CLOSE_ROUNDED,
                                color=FAINT,
                                size=11,
                            ),
                            action_button(
                                "阅读",
                                icon=ft.Icons.MENU_BOOK_ROUNDED,
                                variant="secondary",
                                height=36,
                                font_size=11.5,
                                on_click=lambda _e=None, n=note: self._open_note(n),
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=10,
            ),
            padding=17,
        )

    # -------------------------------------------------------------- actions
    def _export_pdf(self, note: dict) -> None:
        """v1.3.0：报告导出为 PDF（含标题/类型/级别，本地渲染）。"""
        try:
            from ..pdf_export import export_note

            path = export_note(self._data_dir, note)
        except Exception as exc:
            traceback.print_exc()
            self.app.notify(f"PDF 导出失败：{exc}", "error")
            return
        if path is None:
            self.app.notify("PDF 导出失败：报告内容为空或缺少中文字体。", "error")
            return
        self.app.notify(f"已导出 PDF：{path.name}", "success")
        try:
            os.startfile(str(path))  # noqa: S606
        except OSError:
            pass

    def _refresh(self) -> None:
        self.app.render()
        self.app.notify("报告列表已刷新。", "success")

    def _confirm_delete(self, note: dict) -> None:
        from ..notes import delete_note

        def remove() -> None:
            enabled = bool(self.app.store.settings_get("recycle_enabled", True))
            if enabled:
                try:
                    from ..recycle import put as bin_put, put_note_file

                    moved = put_note_file(self._data_dir, note)
                    if moved is not None:
                        bin_put(
                            self._data_dir,
                            kind="note",
                            item_id=note.get("id", ""),
                            title=note.get("title", "")[:46],
                            payload={"title": note.get("title", ""), "kind": note.get("kind", "")},
                        )
                        self.app.render()
                        self.app.notify("已移入回收站，可在「设置」里恢复。", "success")
                        return
                    # 文件已被外部移动：退回直接删除，但清理可能的残留条目
                except Exception:
                    traceback.print_exc()
            if delete_note(self._data_dir, note["id"]):
                self.app.render()
                self.app.notify("报告已删除。", "success")
            else:
                self.app.notify("删除失败：报告文件可能已被移动。", "error")

        self.app.confirm(
            "删除这份报告？",
            f"将把「{note.get('title', '')[:40]}」移入回收站（可在设置中恢复）。历史成绩与错题记录不受影响。",
            confirm_label="删除",
            danger=True,
            on_confirm=remove,
        )

    def _open_note(self, note: dict) -> None:
        content = ft.Column(
            [
                ft.Markdown(
                    value=note["markdown"],
                    selectable=True,
                    extension_set=ft.MarkdownExtensionSet.GITHUB_FLAVORED,
                    soft_line_break=True,
                    shrink_wrap=False,
                ),
            ],
            spacing=0,
            scroll=ft.ScrollMode.AUTO,
        )
        kind = note["kind"]
        color, tint, icon = KIND_STYLE.get(kind, (MINT, "#EDF5F2", ft.Icons.ARTICLE_ROUNDED))
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Row(
                [
                    icon_box(icon, color=color, bg=tint, size=36, icon_size=17, radius=11),
                    ft.Column(
                        [
                            ft.Text(note["title"], size=17, weight=ft.FontWeight.W_700, color=INK, max_lines=2),
                            ft.Text(
                                " · ".join(
                                    x
                                    for x in [
                                        kind_label(kind),
                                        note.get("level", ""),
                                        full_date(note.get("created_at", "")),
                                    ]
                                    if x
                                ),
                                size=11,
                                color=FAINT,
                            ),
                        ],
                        spacing=1,
                        expand=True,
                    ),
                    ft.IconButton(
                        icon=ft.Icons.PICTURE_AS_PDF_ROUNDED,
                        icon_size=19,
                        icon_color=TEAL_DARK,
                        tooltip="导出 PDF",
                        on_click=lambda _e=None, n=note: self._export_pdf(n),
                    ),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self.app._dialog_width(760),
                height=520,
                content=content,
            ),
            actions=[
                action_button(
                    "关闭",
                    variant="secondary",
                    height=40,
                    font_size=12.5,
                    on_click=lambda _e=None: self.app.page.pop_dialog(),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.app.page.show_dialog(dialog)
