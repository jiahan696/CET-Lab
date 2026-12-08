from __future__ import annotations

import os
import traceback
from typing import TYPE_CHECKING

import flet as ft

from ..questions import CATEGORY_LABELS
from ..scoring import is_correct
from ..skill_bridge import pending_note_tasks, wake_teleagent, write_note_task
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
    progress_track,
    text_action,
    DIALOG_BG,
    SURFACE,
)
from ..utils import full_date, short_date
from .qcomponents import (
    answer_text,
    explanation_block,
    material_block,
    option_item,
    question_prompt,
)

if TYPE_CHECKING:
    from ..app import CETApp


CATEGORY_STYLE = {
    "listening": (TEAL, TEAL_LIGHT, ft.Icons.HEADPHONES_ROUNDED),
    "reading": (INDIGO, INDIGO_LIGHT, ft.Icons.MENU_BOOK_ROUNDED),
    "translation": (WARNING, SAND, ft.Icons.TRANSLATE_ROUNDED),
}


def category_style(category: str):
    """v1.3.0：运行时读主题令牌（换肤后分类色即时更新）。"""
    import cetapp.theme as _t

    mapping = {
        "listening": (_t.TEAL, _t.TEAL_LIGHT, ft.Icons.HEADPHONES_ROUNDED),
        "reading": (_t.INDIGO, _t.INDIGO_LIGHT, ft.Icons.MENU_BOOK_ROUNDED),
        "translation": (_t.WARNING, _t.SAND, ft.Icons.TRANSLATE_ROUNDED),
    }
    return mapping.get(category, (_t.TEAL, _t.TEAL_LIGHT, ft.Icons.BOOKMARK_ROUNDED))


class WrongbookView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.store = app.store

    def build(self) -> ft.Control:
        items = self._items()
        header = ft.Row(
            [
                ft.Column(
                    [
                        eyebrow("REVIEW DESK · 错题复盘"),
                        heading("错题本", size=27),
                        body("做错的题自动收录。重做、移除，或清空后重新开始。", size=12.5),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Column(
                    [
                        pill(
                            f"{len(items)} 道待复习",
                            icon=ft.Icons.BOOKMARK_ROUNDED,
                            bg=BLUSH,
                            fg=DANGER,
                        ),
                        action_button(
                            "导出 PDF",
                            icon=ft.Icons.PICTURE_AS_PDF_ROUNDED,
                            variant="secondary",
                            height=36,
                            font_size=11.5,
                            on_click=self._export_pdf,
                        ),
                        action_button(
                            "错题归纳",
                            icon=ft.Icons.SUMMARIZE_ROUNDED,
                            variant="secondary",
                            height=36,
                            font_size=11.5,
                            on_click=self._push_teleagent_task,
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
                if items
                else pill("0 道待复习", icon=ft.Icons.DONE_ALL_ROUNDED, bg=SUCCESS_BG, fg=SUCCESS),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
        )
        summary = self._summary(items)
        if not items:
            content = glass_card(
                empty_state(
                    "错题本还是空的",
                    "专项刷题或模考中答错的题会自动出现在这里。",
                    icon=ft.Icons.BOOKMARK_BORDER_ROUNDED,
                    action=ft.Row(
                        [
                            action_button(
                                "去专项刷题",
                                icon=ft.Icons.EDIT_NOTE_ROUNDED,
                                on_click=lambda: self.app.navigate("practice"),
                            ),
                            action_button(
                                "开始模考",
                                variant="secondary",
                                on_click=lambda: self.app.navigate("exam"),
                            ),
                        ],
                        spacing=10,
                        scroll=ft.ScrollMode.AUTO,
                    ),
                ),
                padding=16,
            )
        else:
            cards = [self._card(item, self._question(item)) for item in items]
            content = ft.Column(cards, spacing=12)
        return ft.Column([header, summary, content], spacing=16)

    def _items(self) -> list[dict]:
        by_id = {q["id"]: q for q in self.app.questions}
        for paper in self.app.library.papers:
            for q in self.app.library_questions(paper):
                by_id[q["id"]] = q
        items = [item for item in self.store.wrong_items() if item.get("question_id") in by_id]
        return items

    def _question(self, item: dict) -> dict:
        qid = item.get("question_id")
        for q in self.app.questions:
            if q["id"] == qid:
                return q
        for paper in self.app.library.papers:
            for q in self.app.library_questions(paper):
                if q["id"] == qid:
                    return q
        raise StopIteration(qid)

    def _summary(self, items: list[dict]) -> ft.Control:
        counts = {cat: 0 for cat in CATEGORY_STYLE}
        for item in items:
            try:
                q = self._question(item)
                counts[q["category"]] += 1
            except StopIteration:
                pass
        cells = []
        for category in CATEGORY_STYLE:
            color, tint, icon = category_style(category)
            cells.append(
                ft.Container(
                    content=ft.Row(
                        [
                            icon_box(icon, color=color, bg=tint, size=32, icon_size=15, radius=10),
                            ft.Column(
                                [
                                    ft.Text(CATEGORY_LABELS[category], size=11, color=FAINT),
                                    ft.Text(f"{counts[category]} 道", size=15, weight=ft.FontWeight.W_700, color=INK),
                                ],
                                spacing=0,
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    padding=ft.Padding.symmetric(horizontal=12, vertical=9),
                    bgcolor=ft.Colors.with_opacity(0.44, SURFACE),
                    border=ft.Border.all(1, LINE_SOFT),
                    border_radius=13,
                    expand=True,
                )
            )
        return glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.INSIGHTS_ROUNDED, size=15, color=TEAL),
                            ft.Text("错题分布", size=11, weight=ft.FontWeight.W_700, color=INK),
                            ft.Container(expand=True),
                            ft.Text(
                                "点击「重做」立即开始",
                                size=11.5,
                                color=FAINT,
                                no_wrap=True,
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(cells, spacing=8),
                ],
                spacing=11,
            ),
            padding=14,
            radius=18,
            fill=0.58,
        )

    def _card(self, item: dict, question: dict) -> ft.Control:
        category = question.get("category", "reading")
        color, tint, icon = category_style(category)
        wrong_count = int(item.get("wrong_count", 1))
        meta = ft.Row(
            [
                pill(CATEGORY_LABELS.get(category, category), bg=tint, fg=color, size=11.5),
                pill(question.get("level", "CET-4"), bg=SKY, fg=INK_SOFT, size=11.5),
                ft.Text(
                    f"错 {wrong_count} 次",
                    size=11,
                    color=DANGER,
                    weight=ft.FontWeight.W_600,
                    no_wrap=True,
                ),
                ft.Container(expand=True),
                ft.Text(
                    short_date(item.get("last_wrong_at", "")),
                    size=11.5,
                    color=FAINT,
                    no_wrap=True,
                ),
            ],
            spacing=7,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        return glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(icon, color=color, bg=tint, size=38, icon_size=18, radius=12),
                            ft.Column(
                                [
                                    meta,
                                    ft.Text(
                                        question.get("question", ""),
                                        size=14.5,
                                        weight=ft.FontWeight.W_600,
                                        color=INK,
                                        max_lines=2,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        style=ft.TextStyle(height=1.45),
                                    ),
                                ],
                                spacing=6,
                                expand=True,
                            ),
                        ],
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    divider(),
                    ft.Row(
                        [
                            ft.Text(
                                f"上次答案  {answer_text(item.get('last_answer'))}",
                                size=11,
                                color=FAINT,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            text_action(
                                "移除",
                                lambda q=question: self._confirm_remove(q),
                                icon=ft.Icons.CLOSE_ROUNDED,
                                color=FAINT,
                                size=11,
                            ),
                            action_button(
                                "重做本题",
                                icon=ft.Icons.REPLAY_ROUNDED,
                                variant="secondary",
                                height=36,
                                font_size=11.5,
                                on_click=lambda q=question: self._open_redo(q),
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=11,
            ),
            padding=17,
        )

    # ---------------------------------------------------------------- actions
    def _export_pdf(self, _e=None) -> None:
        """v1.3.0：错题本导出为 PDF（本地渲染，含解析与上次答案）。"""
        rows = []
        for item in self._items():
            try:
                question = self._question(item)
            except StopIteration:
                continue
            rows.append(
                {
                    "number": question.get("raw_id", ""),
                    "category": CATEGORY_LABELS.get(question.get("category", ""), ""),
                    "section": question.get("section", ""),
                    "question": question.get("question", ""),
                    "material": (question.get("material", "") or "")[:600],
                    "options": [
                        (chr(65 + i), str(option))
                        for i, option in enumerate(question.get("options", []))
                    ],
                    "correct": question.get("answers", []),
                    "last_answer": item.get("last_answer", []),
                    "wrong_count": item.get("wrong_count", 1),
                    "redo_count": item.get("redo_count", 0),
                    "last_wrong_at": item.get("last_wrong_at", ""),
                    "explanation": question.get("explanation", "") or "",
                }
            )
        if not rows:
            self.app.notify("错题本是空的，没有可导出的内容。", "warning")
            return
        try:
            from ..pdf_export import export_wrongbook

            path = export_wrongbook(self.store.path.parent, rows)
        except Exception as exc:
            traceback.print_exc()
            self.app.notify(f"PDF 导出失败：{exc}", "error")
            return
        if path is None:
            self.app.notify("PDF 导出失败：未找到可用的中文字体。", "error")
            return
        self.app.notify(f"已导出 PDF（{len(rows)} 题）：{path.name}", "success")
        try:
            os.startfile(str(path))  # noqa: S606 - 导出成功后打开 PDF 供用户查看
        except OSError:
            pass

    def _bin_one(self, qid: str, title: str) -> None:
        """v1.3.0：错题移除 → 优先软删除进回收站。"""
        payload = dict(self.store.data.get("wrongbook", {}).get(qid) or {})
        enabled = bool(self.store.settings_get("recycle_enabled", True))
        if enabled and payload:
            try:
                from ..recycle import put as bin_put

                bin_put(
                    self.store.path.parent,
                    kind="wrong",
                    item_id=qid,
                    title=title,
                    payload=payload,
                )
                self.store.remove_wrong(qid)
                self.app.notify("已移入回收站，可在「设置」里恢复。", "success")
            except Exception:
                traceback.print_exc()
                self.store.remove_wrong(qid)
                self.app.notify("已从错题本移除。", "success")
        else:
            self.store.remove_wrong(qid)
            self.app.notify("已从错题本移除。", "success")

    def _push_teleagent_task(self, _e=None) -> None:
        """v1.4.0：错题归纳先弹通道选择框（TeleAgent 桥 / 外部配置 AI）。"""
        from ..channel import choose_channel

        items = self._items()
        if not items:
            self.app.notify("错题本是空的，先做一些题再来归纳。", "warning")
            return
        choose_channel(
            self.app,
            title="选择错题归纳方式",
            description=f"把当前 {len(items)} 道错题生成一份归纳报告（错误归因 / 逐一讲解 / 补救建议），完成后在「报告」页查看。",
            tele_caption="落报告任务 → 自动唤醒 TeleAgent，触发语已预填剪贴板，粘贴发送即可；报告写回后自动出现在「报告」页。",
            ai_caption="用已配置的 AI 接口在本机直接生成归纳报告（生成中弹进度窗，完成后自动保存到「报告」页）。",
            on_teleagent=self._push_teleagent_bridge,
            on_ai=self._summary_via_ai,
        )

    def _summary_via_ai(self) -> None:
        """外部 AI：本机生成错题归纳报告 → 存入 notes。"""
        from ..ai_notes import generate_error_note

        rows = self._error_rows()
        if not rows:
            self.app.notify("没有可归纳的错题。", "warning")
            return
        status = ft.Text("AI 正在归纳错题…", size=12, color=INK)
        bar = progress_track(0.2, height=7, color=TEAL)
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Row(
                [
                    icon_box(ft.Icons.QUERY_STATS_ROUNDED, color=INDIGO, bg=INDIGO_LIGHT, size=36, icon_size=17, radius=11),
                    ft.Text("AI 生成归纳报告", size=17, weight=ft.FontWeight.W_700, color=INK),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self.app._dialog_width(430),
                content=ft.Column(
                    [status, bar, ft.Text(f"{len(rows)} 道错题 · 错误归因 / 逐一讲解 / 补救建议。", size=11, color=FAINT)],
                    spacing=12,
                ),
            ),
        )
        self.app.page.show_dialog(dialog)

        async def run() -> None:
            try:
                note = await generate_error_note(
                    self.app.ai,
                    self.store.path.parent,
                    rows,
                    level=(rows[0].get("level", "") if rows else ""),
                )
            except Exception as exc:
                traceback.print_exc()
                try:
                    self.app.page.pop_dialog()
                except Exception:
                    pass
                self.app.notify(f"AI 归纳生成失败：{exc}", "error")
                return
            try:
                self.app.page.pop_dialog()
            except Exception:
                pass
            self.app.notify(f"归纳报告已生成：{note.get('title', '')}（报告页可读）", "success")
            try:
                self.app.navigate("notes")
            except Exception:
                pass

        self.app.page.run_task(run)

    def _error_rows(self) -> list[dict]:
        """当前错题打包为报告行（TeleAgent 桥与外部 AI 共用同一数据结构）。"""
        rows = []
        for item in self._items():
            try:
                question = self._question(item)
            except StopIteration:
                continue
            rows.append(
                {
                    "question_id": question.get("id", ""),
                    "number": question.get("raw_id", ""),
                    "category": question.get("category", ""),
                    "level": question.get("level", ""),
                    "section": question.get("section", ""),
                    "question": question.get("question", ""),
                    "options": [str(o) for o in question.get("options", [])],
                    "answers": question.get("answers", []),
                    "last_answer": item.get("last_answer", []),
                    "wrong_count": item.get("wrong_count", 1),
                    "explanation": (question.get("explanation", "") or "")[:400],
                    "material": (question.get("material", "") or "")[:600],
                }
            )
        return rows

    def _push_teleagent_bridge(self) -> None:
        """TeleAgent 桥：落 note 任务 + 唤醒客户端（原方式）。"""
        pending = pending_note_tasks(self.store.path.parent, note_type="error")
        if pending:
            self.app.notify(
                "已有一个待处理的错题归纳任务：TeleAgent 会自动生成，稍后到「报告」页查看。",
                "info",
            )
            return
        rows = self._error_rows()
        if not rows:
            self.app.notify("没有可归纳的错题。", "warning")
            return
        task = write_note_task(
            self.store.path.parent,
            note_type="error",
            title=f"错题归纳（{len(rows)} 题）",
            level=rows[0].get("level", ""),
            items=rows,
        )
        wake = wake_teleagent(self.store.path.parent, kind="note")
        if wake["clipboard"]:
            self.app.notify(
                "已唤醒 TeleAgent：切过去按 Ctrl+V 回车发送，归纳报告生成后在「报告」页直接查看。",
                "success",
            )
        else:
            self.app.notify(
                "归纳任务已创建：在 TeleAgent 中说「处理四六级报告任务」即可开始，生成后在「报告」页查看。",
                "info",
            )

    def _confirm_remove(self, question: dict) -> None:
        def remove() -> None:
            self._bin_one(
                question["id"],
                f"{CATEGORY_LABELS.get(question.get('category', ''), '')}题 · {(question.get('question', '') or '')[:30]}",
            )
            self.app.render()

        self.app.confirm(
            "移除这道错题？",
            f"将从错题本中移除「{question.get('question', '')[:40]}…」；已开启回收站，稍后可在设置中恢复。",
            confirm_label="移除",
            danger=True,
            on_confirm=remove,
        )

    def _confirm_clear(self) -> None:
        def clear() -> None:
            enabled = bool(self.store.settings_get("recycle_enabled", True))
            if enabled:
                try:
                    from ..recycle import put as bin_put

                    for qid, payload in list((self.store.data.get("wrongbook", {}) or {}).items()):
                        payload = dict(payload or {})
                        bin_put(
                            self.store.path.parent,
                            kind="wrong",
                            item_id=str(qid),
                            title=f"错题 · {str(payload.get('question_id', qid))[:30]}",
                            payload=payload,
                        )
                except Exception:
                    traceback.print_exc()
            self.store.clear_wrong()
            self.app.render()
            if enabled:
                self.app.notify("错题本已清空：全部条目已移入回收站。", "success")
            else:
                self.app.notify("错题本已全部清空。", "success")

        self.app.confirm(
            "清空全部错题？",
            "所有错题记录将被移入回收站（或直接删除，若已在设置中关闭回收站）。历史成绩与练习记录不受影响。",
            confirm_label="全部清空",
            danger=True,
            on_confirm=clear,
        )

    # ------------------------------------------------------------------ redo
    def _open_redo(self, question: dict) -> None:
        state: dict = {"selection": [], "revealed": False, "ok": False}
        content_host = ft.Container()
        dialog_holder: dict = {"dialog": None}

        def close() -> None:
            self.app.page.pop_dialog()
            self.app.render()

        def choose(key: str) -> None:
            if state["revealed"]:
                return
            if question.get("type") == "multiple":
                if key in state["selection"]:
                    state["selection"].remove(key)
                else:
                    state["selection"].append(key)
            else:
                state["selection"] = [key]
            refresh()

        def submit() -> None:
            if state["revealed"]:
                return
            if not state["selection"]:
                self.app.notify("请先选择答案。", "warning")
                return
            ok = is_correct(question, state["selection"])
            state["revealed"] = True
            state["ok"] = ok
            self.store.note_redo(question["id"])
            self.store.record_practice(question.get("category", "reading"), ok)
            if not ok:
                self.store.add_wrong(question, state["selection"], "wrongbook")
            refresh()

        def remove() -> None:
            self._bin_one(
                question["id"],
                f"已掌握 · {(question.get('question', '') or '')[:30]}",
            )
            self.app.page.pop_dialog()
            self.app.render()
            self.app.notify("已移入回收站：答对的错题稍后可在设置里恢复。", "success")

        def again() -> None:
            state["selection"] = []
            state["revealed"] = False
            state["ok"] = False
            refresh()

        def refresh() -> None:
            options = []
            for i, text in enumerate(question.get("options", [])):
                key = chr(65 + i)
                status = "idle"
                if state["revealed"]:
                    if key in question.get("answers", []):
                        status = "correct"
                    elif key in state["selection"]:
                        status = "wrong"
                options.append(
                    option_item(
                        key,
                        text,
                        selected=key in state["selection"],
                        on_click=choose,
                        status=status,
                        disabled=state["revealed"],
                        on_select=lambda t: self.app.translate_selection(t, source="错题选项"),
                    )
                )
            children: list[ft.Control] = [
                ft.Row(
                    [
                        pill(
                            CATEGORY_LABELS.get(question.get("category", ""), ""),
                            bg=TEAL_LIGHT,
                            fg=TEAL_DARK,
                            size=11.5,
                        ),
                        pill(question.get("level", "CET-4"), bg=SKY, fg=INK_SOFT, size=11.5),
                        ft.Container(expand=True),
                        ft.Text(
                            f"第 {question.get('number', '')} 题 · 重做",
                            size=11.5,
                            color=FAINT,
                        ),
                    ],
                    spacing=7,
                ),
                material_block(
                    question,
                    compact=True,
                    on_select=lambda t: self.app.translate_selection(t, source="错题材料"),
                ),
                question_prompt(
                    question,
                    on_select=lambda t: self.app.translate_selection(t, source=f"错题第 {question.get('number', '')} 题"),
                ),
                ft.Text(
                    "多选题：选出所有正确答案。" if question.get("type") == "multiple" else "请选择一个选项。",
                    size=11,
                    color=FAINT,
                ),
                ft.Column(options, spacing=8, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
            ]
            if state["revealed"]:
                children.append(
                    explanation_block(question, state["selection"], is_ok=state["ok"])
                )
                actions = [
                    action_button(
                        "再练一次",
                        variant="secondary",
                        height=38,
                        font_size=11.5,
                        width=104,
                        on_click=again,
                    )
                ]
                if state["ok"]:
                    actions.append(
                        action_button(
                            "移出错题本",
                            icon=ft.Icons.DONE_ALL_ROUNDED,
                            height=38,
                            font_size=11.5,
                            width=128,
                            on_click=remove,
                        )
                    )
                actions.append(
                    action_button(
                        "关闭",
                        variant="secondary",
                        height=38,
                        font_size=11.5,
                        width=86,
                        on_click=close,
                    )
                )
            else:
                actions = [
                    action_button(
                        "关闭",
                        variant="secondary",
                        height=38,
                        font_size=11.5,
                        width=86,
                        on_click=close,
                    )
                ]
            if state["revealed"] is False:
                children.append(
                    ft.Row(
                        [
                            ft.Container(expand=True),
                            action_button(
                                "提交答案",
                                icon=ft.Icons.CHECK_ROUNDED,
                                height=40,
                                font_size=12,
                                on_click=submit,
                            ),
                        ]
                    )
                )
            content_host.content = ft.Column(children, spacing=12)
            if dialog_holder.get("dialog") is not None:
                dialog_holder["dialog"].actions = actions
            try:
                self.app.page.update()
            except Exception:
                pass

        dialog = ft.AlertDialog(
            modal=True,
            scrollable=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Row(
                [
                    icon_box(ft.Icons.REPLAY_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=36, icon_size=17, radius=11),
                    ft.Text("错题重做", size=18, weight=ft.FontWeight.W_700, color=INK),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self.app._dialog_width(620),
                content=content_host,
            ),
            actions=[],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        dialog_holder["dialog"] = dialog
        refresh()
        self.app.page.show_dialog(dialog)
