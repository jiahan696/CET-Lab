"""精听 · listening drill.

A standalone study tool: pick a paper that has audio, split the listening track
into items (Conversation 1, Passage 1, …) and loop one item at a time.

It is deliberately independent from the timed mock exam: nothing here is called
from ``paper_exam.py`` and the exam never reads the segment cache.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any

import flet as ft
from flet_audio import Audio, AudioState

from ..listening_jobs import STATE_CANCELLED, STATE_DONE, STATE_ERROR, STATE_RUNNING
from ..listening_media import MODELS, model_ready
from ..listening_split import (
    build_document,
    clamp_range,
    delete_item,
    items_from_document,
    merge_with_next,
    playback_action,
    playback_range,
    rename_item,
    segments_stale,
    set_end,
    set_start,
    split_item_at,
    validate,
)
from ..theme import (
    DANGER,
    DANGER_BG,
    FAINT,
    INDIGO,
    INDIGO_LIGHT,
    INK,
    INK_SOFT,
    MUTED,
    SAND,
    SKY,
    SUCCESS,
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
)
from ..utils import fmt_clock

if TYPE_CHECKING:
    from ..app import CETApp

KIND_STYLE: dict[str, tuple[str, str, str]] = {
    "conversation": ("对话", TEAL, TEAL_LIGHT),
    "passage": ("短文", INDIGO, INDIGO_LIGHT),
    "recording": ("录音", WARNING, SAND),
    "lecture": ("讲座", WARNING, SAND),
    "dialogue": ("对话", TEAL, TEAL_LIGHT),
    "interview": ("访谈", INDIGO, INDIGO_LIGHT),
    "report": ("报道", INDIGO, INDIGO_LIGHT),
    "talk": ("演讲", WARNING, SAND),
    "story": ("故事", INDIGO, INDIGO_LIGHT),
    "unknown": ("片段", MUTED, "#F1F3F5"),
}

SPEEDS = (0.75, 1.0, 1.25)


class ListenDrillView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.library = app.library
        self.audio: Audio | None = None
        self._audio_registered = False
        self._audio_src: str | None = None
        self._paper_id: str | None = None
        self._items: list[dict[str, Any]] = []
        self._document: dict[str, Any] | None = None
        self._loop = True
        self._include_questions = False
        self._speed = 1.0
        self._playing_id: str | None = None
        self._playing_range: tuple[float, float] | None = None
        self._seeking = False
        self._last_position = 0.0
        self._duration = 0.0
        self._bar = None
        self._pos_text = None
        self._status_text = None
        self._progress_bar = None
        self._progress_text = None
        self._watching = False
        self._loaded_id: str | None = None
        self._stale_reason: str | None = None
        self._sha_cache: dict[str, tuple[float, str]] = {}
        self._last_width: float | None = None

    # ------------------------------------------------------------------ helpers
    def _papers(self) -> list[dict[str, Any]]:
        return self.library.papers_with_audio()

    def _current_paper(self) -> dict[str, Any] | None:
        papers = self._papers()
        if not papers:
            return None
        if self._paper_id:
            for paper in papers:
                if paper.get("paper", {}).get("id") == self._paper_id:
                    return paper
        paper = papers[0]
        self._paper_id = paper.get("paper", {}).get("id")
        return paper

    def _load_items(self, paper: dict[str, Any] | None) -> None:
        if paper is None:
            self._items = []
            self._document = None
            self._loaded_id = None
            self._stale_reason = None
            return
        try:
            document = self.library.load_segments(paper)
        except (OSError, ValueError, TypeError):
            document = None
        self._document = document
        try:
            self._items = items_from_document(document)
        except (TypeError, ValueError):
            self._items = []
        self._loaded_id = paper.get("paper", {}).get("id")
        self._stale_reason = None
        audio = self.library.audio_path(paper)
        if document and self._items and audio is not None:
            self._stale_reason = segments_stale(
                document, self._audio_sha1(audio), self.app.store.asr_model()
            )

    def _audio_sha1(self, path) -> str:
        from ..listening_media import sha1_file

        key = str(path)
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            return ""
        cached = self._sha_cache.get(key)
        if cached and abs(cached[0] - mtime) < 0.001:
            return cached[1]
        try:
            digest = sha1_file(Path(path))
        except OSError:
            return ""
        self._sha_cache[key] = (mtime, digest)
        return digest

    def _paper_title(self, paper: dict[str, Any]) -> str:
        meta = paper.get("paper", {})
        title = meta.get("title") or "未命名试卷"
        level = meta.get("level") or ""
        return f"{title} · {level}" if level else title

    def _kind_style(self, kind: str) -> tuple[str, str, str]:
        return KIND_STYLE.get(kind, KIND_STYLE["unknown"])

    def _item_by_id(self, item_id: str | None) -> dict[str, Any] | None:
        if not item_id:
            return None
        for item in self._items:
            if item.get("id") == item_id:
                return item
        return None

    def _item_position(self, item_id: str | None) -> int:
        for index, item in enumerate(self._items):
            if item.get("id") == item_id:
                return index
        return -1

    def on_leave(self) -> None:
        self._release_audio()

    def on_window_resize(self, width: float) -> None:
        """Re-lay out when the OS window changes size (DPI makes page.width stale)."""
        try:
            width = float(width)
        except (TypeError, ValueError):
            return
        if self._last_width is None:
            self._last_width = width
            return
        if abs(width - self._last_width) > 6:
            self._last_width = width
            self.app.rerender()

    def _dpi_scale(self) -> float:
        """Windows display scale (1.0 / 1.25 / 1.5 …); flet reports physical px."""
        try:
            import ctypes

            dpi = ctypes.windll.user32.GetDpiForSystem()
            if dpi:
                return max(1.0, dpi / 96.0)
        except Exception:
            pass
        return 1.0

    def _card_width(self) -> int:
        try:
            physical = float(self.app.page.width or 1200)
        except (TypeError, ValueError):
            physical = 1200.0
        logical = physical / self._dpi_scale()
        return int(max(320.0, min(1180.0, logical - 36.0)))

    def _release_audio(self) -> None:
        audio = self.audio
        self.audio = None
        self._audio_registered = False
        self._audio_src = None
        self._playing_range = None
        if audio is None:
            return
        try:
            self.app.page.services.remove(audio)
        except (ValueError, AttributeError):
            pass

    # -------------------------------------------------------------------- view
    def build(self) -> ft.Control:
        papers = self._papers()
        header = self._header(papers)
        if not papers:
            return self._stack(
                [
                    header,
                    self._card(
                        empty_state(
                            "还没有可精听的音频",
                            "精听需要试卷自带的听力音频。先到「导入试卷」上传 PDF 和音频，回来就能切分。",
                            icon=ft.Icons.HEADPHONES_ROUNDED,
                            action=ft.Row(
                                [
                                    action_button(
                                        "去导入试卷",
                                        icon=ft.Icons.UPLOAD_FILE_ROUNDED,
                                        on_click=lambda: self.app.navigate("import"),
                                    )
                                ],
                                alignment=ft.MainAxisAlignment.CENTER,
                            ),
                        ),
                        padding=16,
                    ),
                ]
            )

        paper = self._current_paper()
        assert paper is not None
        if self._loaded_id != paper.get("paper", {}).get("id"):
            self._load_items(paper)
        paper_id = paper.get("paper", {}).get("id") or ""
        job = self.app.listening.job(paper_id)
        if job is not None and job.state == STATE_RUNNING and not self._watching:
            self._watching = True
            self.app.page.run_task(self._watch_job, paper_id)
        return self._stack([header, self._toolbar(papers, paper), self._body(paper)])

    def _card(self, content: ft.Control, *, padding: int = 16) -> ft.Control:
        return glass_card(content, padding=padding, width=self._card_width())

    def _stack(self, blocks: list[ft.Control]) -> ft.Control:
        return ft.Column(blocks, spacing=14)

    def _header(self, papers: list[dict[str, Any]]) -> ft.Control:
        return ft.Column(
            [
                eyebrow("LISTENING DRILL · 精听"),
                heading("精听工作台", size=27),
                body(
                    "把整段听力切成一个个对话 / 短文，单独循环听某一段；切错了可以随时改。与模考互不影响。",
                    size=12.5,
                ),
                ft.Row(
                    [
                        pill(
                            f"{len(papers)} 套带音频试卷",
                            icon=ft.Icons.AUDIOTRACK_ROUNDED,
                            bg=TEAL_LIGHT,
                            fg=TEAL_DARK,
                        ),
                        pill("仅本地处理", icon=ft.Icons.LOCK_OUTLINE_ROUNDED, bg=SKY, fg=INDIGO),
                    ],
                    spacing=8,
                    wrap=True,
                ),
            ],
            spacing=6,
        )

    # ----------------------------------------------------------------- toolbar
    def _toolbar(self, papers: list[dict[str, Any]], paper: dict[str, Any]) -> ft.Control:
        picker = ft.Dropdown(
            value=paper.get("paper", {}).get("id"),
            width=270,
            options=[
                ft.DropdownOption(key=p.get("paper", {}).get("id"), text=self._paper_title(p))
                for p in papers
                if p.get("paper", {}).get("id")
            ],
            on_select=self._on_paper_change,
        )
        model_picker = ft.Dropdown(
            value=self.app.store.asr_model(),
            width=130,
            options=[ft.DropdownOption(key=name, text=name) for name in MODELS],
            on_select=self._on_model_change,
        )
        paper_id = paper.get("paper", {}).get("id") or ""
        job = self.app.listening.job(paper_id)
        running = job is not None and job.state == STATE_RUNNING
        actions: list[ft.Control] = []
        if running:
            actions.append(
                action_button(
                    "取消分析",
                    icon=ft.Icons.STOP_CIRCLE_OUTLINED,
                    variant="secondary",
                    height=38,
                    font_size=12.5,
                    on_click=lambda: self._cancel_analysis(paper),
                )
            )
        else:
            actions.append(
                action_button(
                    "重新分析" if self._items else "开始分析",
                    icon=ft.Icons.AUTO_AWESOME_ROUNDED,
                    height=38,
                    font_size=12.5,
                    on_click=lambda: self._start_analysis(paper),
                )
            )
            if not self._items:
                actions.append(
                    action_button(
                        "手动切分",
                        icon=ft.Icons.CONTENT_CUT_ROUNDED,
                        variant="secondary",
                        height=38,
                        font_size=12.5,
                        on_click=lambda: self._manual_item(paper),
                    )
                )
            actions.append(
                action_button(
                    "导入试卷",
                    icon=ft.Icons.UPLOAD_FILE_ROUNDED,
                    variant="secondary",
                    height=38,
                    font_size=12.5,
                    on_click=lambda: self.app.navigate("import"),
                )
            )
            if self._items:
                actions.append(
                    action_button(
                        "删除切分",
                        icon=ft.Icons.CLEAR_ALL_ROUNDED,
                        variant="secondary",
                        height=38,
                        font_size=12.5,
                        on_click=lambda: self._clear_segments(paper),
                    )
                )
            actions.append(
                action_button(
                    "删除此卷",
                    icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                    variant="danger",
                    height=38,
                    font_size=12.5,
                    on_click=lambda: self._delete_paper(paper),
                )
            )
        return self._card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Column(
                                [
                                    ft.Text("试卷", size=10, color=FAINT, weight=ft.FontWeight.W_600),
                                    picker,
                                ],
                                spacing=2,
                            ),
                            ft.Column(
                                [
                                    ft.Text("识别模型", size=10, color=FAINT, weight=ft.FontWeight.W_600),
                                    model_picker,
                                ],
                                spacing=2,
                            ),
                        ],
                        spacing=14,
                        vertical_alignment=ft.CrossAxisAlignment.END,
                    ),
                    ft.Row(actions, spacing=8, wrap=True),
                ],
                spacing=10,
            ),
            padding=16,
        )

    def _on_paper_change(self, event) -> None:
        value = getattr(event.control, "value", None)
        if not value or value == self._paper_id:
            return
        self._release_audio()
        self._paper_id = str(value)
        self._items = []
        self._document = None
        self._playing_id = None
        self._load_items(self.library.get(self._paper_id))
        self.app.rerender()

    def _on_model_change(self, event) -> None:
        value = getattr(event.control, "value", None)
        if value:
            self.app.store.set_asr_model(str(value))

    # -------------------------------------------------------------------- body
    def _body(self, paper: dict[str, Any]) -> ft.Control:
        paper_id = paper.get("paper", {}).get("id") or ""
        job = self.app.listening.job(paper_id)
        if job is not None and job.state == STATE_RUNNING:
            return self._progress_card(job)
        if not self._items:
            return self._empty_analysis(paper, job)
        blocks: list[ft.Control] = []
        if self._stale_reason:
            blocks.append(
                ft.Row(
                    [
                        pill(
                            self._stale_reason + "（建议重新分析）",
                            icon=ft.Icons.WARNING_AMBER_ROUNDED,
                            bg=SAND,
                            fg=WARNING,
                        )
                    ],
                    spacing=8,
                    wrap=True,
                )
            )
        blocks.append(self._player(paper))
        blocks.extend(self._item_card(paper, item) for item in self._items)
        return ft.Column(blocks, spacing=12)

    def _progress_card(self, job) -> ft.Control:
        self._progress_bar = progress_track(job.progress.get("percent", 0) / 100.0, height=8, color=TEAL)
        self._progress_text = ft.Text(job.progress.get("message", "分析中…"), size=11.5, color=MUTED)
        total = float(job.progress.get("total_sec", 0) or 0)
        return self._card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(ft.Icons.AUTO_AWESOME_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=40, icon_size=18),
                            ft.Column(
                                [
                                    ft.Text("正在分析听力音频", size=14, weight=ft.FontWeight.W_700, color=INK),
                                    self._progress_text,
                                ],
                                spacing=2,
                                width=max(240, self._card_width() - 200),
                            ),
                            pill(f"{job.progress.get('percent', 0):.0f}%", bg=TEAL_LIGHT, fg=TEAL_DARK),
                        ],
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._progress_bar,
                    ft.Text(
                        "第一次分析会先下载识别模型；分析在后台进行，离开这一页也不会中断。"
                        + (f" 音频总长 {fmt_clock(total)}。" if total else ""),
                        size=10.5,
                        color=FAINT,
                    ),
                ],
                spacing=10,
            ),
            padding=16,
        )

    def _empty_analysis(self, paper: dict[str, Any], job) -> ft.Control:
        model = self.app.store.asr_model()
        ready = model_ready(model, self.app.store.path.parent)
        size_hint = "已就绪" if ready else f"约 {MODELS[model]['approx_mb']} MB"
        error = ""
        if job is not None and job.state == STATE_ERROR:
            error = job.error or "分析失败"
        elif job is not None and job.state == STATE_CANCELLED:
            error = "上次分析已取消"
        children: list[ft.Control] = [
            empty_state(
                "这套试卷还没有切分",
                "点「开始分析」会自动转写并切成 Conversation / Passage / Recording 条目；也可以「手动切分」自己打点。",
                icon=ft.Icons.HEADPHONES_ROUNDED,
                action=ft.Row(
                    [
                        action_button(
                            "开始分析",
                            icon=ft.Icons.AUTO_AWESOME_ROUNDED,
                            on_click=lambda: self._start_analysis(paper),
                        ),
                        action_button(
                            "手动切分",
                            icon=ft.Icons.CONTENT_CUT_ROUNDED,
                            variant="secondary",
                            on_click=lambda: self._manual_item(paper),
                        ),
                    ],
                    spacing=10,
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
            ),
            ft.Row(
                [
                    pill(f"模型 {model}", icon=ft.Icons.MEMORY_ROUNDED, bg=SKY, fg=INDIGO),
                    pill(f"下载体积 {size_hint}", icon=ft.Icons.DOWNLOAD_ROUNDED, bg=SAND, fg=WARNING),
                    *([pill(error, icon=ft.Icons.ERROR_OUTLINE_ROUNDED, bg=DANGER_BG, fg=DANGER)] if error else []),
                ],
                spacing=8,
                wrap=True,
                alignment=ft.MainAxisAlignment.CENTER,
            ),
        ]
        return self._card(ft.Column(children, spacing=6), padding=16)

    # ------------------------------------------------------------------ player
    def _player(self, paper: dict[str, Any]) -> ft.Control:
        item = self._item_by_id(self._playing_id)
        label = item["label"] if item else "未选择条目"
        kind_cn, kind_fg, kind_bg = self._kind_style(item["kind"] if item else "unknown")
        self._bar = progress_track(0, height=6, color=TEAL)
        self._pos_text = ft.Text("00:00", size=10, color=FAINT)
        self._status_text = ft.Text(
            "点条目右侧「精听」开始" if item is None else "播放中",
            size=10,
            color=FAINT,
        )
        return self._card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(ft.Icons.GRAPHIC_EQ_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=42, icon_size=19),
                            ft.Column(
                                [
                                    ft.Row(
                                        [
                                            ft.Text(label, size=15, weight=ft.FontWeight.W_700, color=INK),
                                            pill(kind_cn, bg=kind_bg, fg=kind_fg, size=9),
                                        ],
                                        spacing=8,
                                        tight=True,
                                    ),
                                    self._status_text,
                                ],
                                spacing=2,
                                width=max(240, self._card_width() - 120),
                            ),
                        ],
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._bar,
                    ft.Row(
                        [
                            self._pos_text,
                            *self._transport_buttons(),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=2,
                    ),
                    ft.Row(
                        [
                            ft.Text("循环本条", size=10, color=MUTED),
                            ft.Switch(value=self._loop, on_change=self._on_loop_change),
                            ft.Text("含题目", size=10, color=MUTED),
                            ft.Switch(value=self._include_questions, on_change=self._on_include_change),
                            ft.Dropdown(
                                value=f"{self._speed:g}x",
                                width=86,
                                options=[
                                    ft.DropdownOption(key=f"{speed:g}x", text=f"{speed:g}x")
                                    for speed in SPEEDS
                                ],
                                on_select=self._on_speed_change,
                            ),
                        ],
                        spacing=6,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=8,
            ),
            padding=16,
        )

    def _transport_buttons(self) -> list[ft.Control]:
        return [
            ft.IconButton(
                icon=ft.Icons.SKIP_PREVIOUS_ROUNDED,
                icon_size=16,
                tooltip="上一条",
                on_click=lambda _e: self._step(-1),
            ),
            ft.IconButton(
                icon=ft.Icons.REPLAY_ROUNDED,
                icon_size=17,
                tooltip="从本条开头重播",
                on_click=lambda _e: self._replay_current(),
            ),
            ft.IconButton(
                icon=ft.Icons.SKIP_NEXT_ROUNDED,
                icon_size=16,
                tooltip="下一条",
                on_click=lambda _e: self._step(1),
            ),
            ft.IconButton(
                icon=ft.Icons.STOP_ROUNDED,
                icon_size=16,
                tooltip="停止",
                on_click=lambda _e: self._stop(),
            ),
        ]

    def _on_loop_change(self, event) -> None:
        self._loop = bool(event.control.value)

    def _on_include_change(self, event) -> None:
        self._include_questions = bool(event.control.value)
        item = self._item_by_id(self._playing_id)
        if item is not None:
            self._play(item)

    def _on_speed_change(self, event) -> None:
        raw = str(getattr(event.control, "value", "1x") or "1x").rstrip("x")
        try:
            self._speed = float(raw)
        except ValueError:
            self._speed = 1.0
        if self.audio is not None:
            try:
                self.audio.playback_rate = self._speed
                self.audio.update()
            except Exception:
                pass

    # ---------------------------------------------------------------- item card
    def _item_card(self, paper: dict[str, Any], item: dict[str, Any]) -> ft.Control:
        kind_cn, kind_fg, kind_bg = self._kind_style(item.get("kind", "unknown"))
        start = float(item["start"])
        end = float(item["end"])
        question_start = item.get("question_start")
        _, body_end = playback_range(item, self._include_questions)
        playing = item.get("id") == self._playing_id
        meta_bits = [f"{fmt_clock(start)} – {fmt_clock(end)}", f"时长 {fmt_clock(end - start)}"]
        if question_start is not None:
            meta_bits.append(f"题目 {fmt_clock(float(question_start))} 起")
        transcript_lines = [
            ft.Row(
                [
                    ft.Text(fmt_clock(float(line.get("start", 0.0))), size=9, color=FAINT, width=42),
                    ft.Text(
                        str(line.get("text", "")),
                        size=11.5,
                        color=INK_SOFT if line.get("role") == "speech" else MUTED,
                        selectable=True,
                        width=max(200, self._card_width() - 140),
                    ),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.START,
            )
            for line in item.get("lines", [])
        ]
        return self._card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Container(
                                width=30,
                                height=30,
                                border_radius=10,
                                bgcolor=TEAL_LIGHT if playing else "#EFF4F7",
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    str(item.get("index", "")),
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=TEAL_DARK if playing else MUTED,
                                ),
                            ),
                            ft.Text(item["label"], size=14.5, weight=ft.FontWeight.W_700, color=INK),
                            pill(kind_cn, bg=kind_bg, fg=kind_fg, size=9),
                            *(
                                [pill("手动", bg="#F1F3F5", fg=MUTED, size=9)]
                                if item.get("source") == "manual"
                                else []
                            ),
                        ],
                        spacing=8,
                        tight=True,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Text(
                        " · ".join(meta_bits),
                        size=10,
                        color=FAINT,
                        width=max(200, self._card_width() - 60),
                    ),
                    ft.Row(
                        [
                            action_button(
                                "精听",
                                icon=ft.Icons.PLAY_ARROW_ROUNDED,
                                height=34,
                                font_size=11.5,
                                on_click=lambda i=item: self._play(i),
                            ),
                        ],
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [
                            text_action(
                                "设为起点",
                                lambda i=item: self._use_playhead(i, "start"),
                                icon=ft.Icons.FIRST_PAGE_ROUNDED,
                                size=10.5,
                            ),
                            text_action(
                                "设为终点",
                                lambda i=item: self._use_playhead(i, "end"),
                                icon=ft.Icons.LAST_PAGE_ROUNDED,
                                size=10.5,
                            ),
                            text_action(
                                "拆分",
                                lambda i=item: self._split(i),
                                icon=ft.Icons.CONTENT_CUT_ROUNDED,
                                size=10.5,
                            ),
                            text_action(
                                "合并下一条",
                                lambda i=item: self._merge(i),
                                icon=ft.Icons.MERGE_TYPE_ROUNDED,
                                size=10.5,
                            ),
                            text_action(
                                "改名",
                                lambda i=item: self._rename(i),
                                icon=ft.Icons.DRIVE_FILE_RENAME_OUTLINE_ROUNDED,
                                size=10.5,
                            ),
                            text_action(
                                "删除",
                                lambda i=item: self._delete(i),
                                icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                color=DANGER,
                                size=10.5,
                            ),
                        ],
                        spacing=14,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    *(
                        [
                            divider(),
                            frosted_panel(
                                ft.Column(
                                    [
                                        ft.Text(
                                            f"默认只播正文（到 {fmt_clock(body_end)}），可在上方开「含题目」",
                                            size=9.5,
                                            color=FAINT,
                                        ),
                                        ft.Column(
                                            transcript_lines,
                                            spacing=4,
                                            scroll=ft.ScrollMode.AUTO,
                                            height=min(200, 24 * max(1, len(transcript_lines))),
                                        ),
                                    ],
                                    spacing=6,
                                ),
                                padding=12,
                                fill=0.42,
                            ),
                        ]
                        if transcript_lines
                        else []
                    ),
                ],
                spacing=10,
            ),
            padding=16,
        )

    # ---------------------------------------------------------------- playback
    def _ensure_audio(self, paper: dict[str, Any]) -> Audio | None:
        source = self.library.audio_path(paper)
        if source is None:
            return None
        if self.audio is not None and self._audio_src == str(source):
            return self.audio
        if self.audio is not None:
            self._release_audio()
        self.audio = Audio(
            src=str(source),
            autoplay=False,
            volume=0.9,
            playback_rate=self._speed,
            on_position_change=self._on_position,
            on_state_change=self._on_state,
            on_duration_change=self._on_duration,
        )
        if not self._audio_registered:
            self.app.page.services.append(self.audio)
            self._audio_registered = True
        self._audio_src = str(source)
        return self.audio

    def _play(self, item: dict[str, Any], *, from_position: float | None = None) -> None:
        paper = self._current_paper()
        if paper is None:
            return
        audio = self._ensure_audio(paper)
        if audio is None:
            self.app.notify("这套试卷没有音频文件。", "warning")
            return
        start, end = playback_range(item, self._include_questions)
        start, end = clamp_range(start, end, self._duration or None)
        if from_position is not None:
            start = min(max(from_position, float(item["start"])), end - 0.5)
        self._playing_id = item.get("id")
        self._playing_range = (start, end)
        self._last_position = start
        self.app.page.run_task(self._play_async, start)
        self.app.rerender()

    async def _play_async(self, start: float) -> None:
        audio = self.audio
        if audio is None:
            return
        self._seeking = True
        try:
            audio.playback_rate = self._speed
            audio.update()
            await audio.play(position=ft.Duration(seconds=start))
        except Exception as exc:
            self.app.notify(f"播放失败：{exc}", "error")
        finally:
            self._seeking = False

    def _replay_current(self) -> None:
        item = self._item_by_id(self._playing_id)
        if item is not None:
            self._play(item)
        else:
            self.app.notify("先选一个条目。", "info")

    def _stop(self) -> None:
        self._playing_range = None
        self.app.page.run_task(self._stop_async)

    async def _stop_async(self) -> None:
        audio = self.audio
        if audio is None:
            return
        try:
            await audio.pause()
        except Exception:
            pass

    def _step(self, delta: int) -> None:
        index = self._item_position(self._playing_id)
        if index < 0:
            index = 0 if delta > 0 else len(self._items) - 1
        else:
            index = max(0, min(len(self._items) - 1, index + delta))
        if self._items:
            self._play(self._items[index])

    def _on_duration(self, event) -> None:
        try:
            duration = getattr(event, "duration", None)
            self._duration = float(duration.in_milliseconds) / 1000.0 if duration is not None else 0.0
        except Exception:
            pass

    def _on_position(self, event) -> None:
        position = float(getattr(event, "position", 0) or 0) / 1000.0
        self._last_position = position
        playing_range = self._playing_range
        if playing_range is None:
            return
        start, end = playing_range
        self._render_progress(position, start, end)
        action = playback_action(position, start, end, self._loop)
        if action == "none" or self._seeking:
            return
        if action == "restart":
            self.app.page.run_task(self._restart_async, start)
        else:
            self._playing_range = None
            item = self._item_by_id(self._playing_id)
            name = item["label"] if item else "本条"
            self._set_status(f"「{name}」播放完毕", SUCCESS)
            self.app.page.run_task(self._stop_async)

    async def _restart_async(self, start: float) -> None:
        audio = self.audio
        if audio is None:
            return
        self._seeking = True
        try:
            await audio.play(position=ft.Duration(seconds=start))
        except Exception:
            self._playing_range = None
        finally:
            self._seeking = False

    def _on_state(self, event) -> None:
        state = getattr(event, "state", None)
        if state == AudioState.PLAYING:
            self._set_status("播放中 · 循环" if self._loop else "播放中", TEAL)
        elif state == AudioState.COMPLETED and self._playing_range is not None:
            start, _end = self._playing_range
            if self._loop:
                self.app.page.run_task(self._restart_async, start)
            else:
                self._playing_range = None
                item = self._item_by_id(self._playing_id)
                name = item["label"] if item else "本条"
                self._set_status(f"「{name}」播放完毕", SUCCESS)

    def _render_progress(self, position: float, start: float, end: float) -> None:
        span = max(0.001, end - start)
        ratio = min(1.0, max(0.0, (position - start) / span))
        if self._bar is not None:
            self._bar.value = ratio
            try:
                self._bar.update()
            except Exception:
                pass
        if self._pos_text is not None:
            self._pos_text.value = f"{fmt_clock(max(0.0, position - start))} / {fmt_clock(span)}"
            try:
                self._pos_text.update()
            except Exception:
                pass

    def _set_status(self, message: str, color: str = FAINT) -> None:
        if self._status_text is None:
            return
        self._status_text.value = message
        self._status_text.color = color
        try:
            self._status_text.update()
        except Exception:
            pass

    # ----------------------------------------------------------------- analysis
    def _start_analysis(self, paper: dict[str, Any]) -> None:
        audio = self.library.audio_path(paper)
        if audio is None:
            self.app.notify("这套试卷没有音频文件。", "warning")
            return
        model = self.app.store.asr_model()

        def launch() -> None:
            if model_ready(model, self.app.store.path.parent):
                self._launch_job(paper, model)
                return
            self.app.confirm(
                "需要先下载识别模型",
                f"模型 {model} 约 {MODELS[model]['approx_mb']} MB，只需下载一次，之后完全离线可用。"
                f"下载后会在本机 CPU 上转写这套听力。继续吗？",
                confirm_label="下载并分析",
                on_confirm=lambda: self._launch_job(paper, model),
            )

        if self._items:
            self.app.confirm(
                "重新分析？",
                "已有的切分（包括手动修改）会被新结果覆盖。",
                confirm_label="重新分析",
                danger=True,
                on_confirm=launch,
            )
            return
        launch()

    def _launch_job(self, paper: dict[str, Any], model: str) -> None:
        paper_id = paper.get("paper", {}).get("id") or ""
        audio = self.library.audio_path(paper)
        if audio is None:
            return
        self.app.listening.start(paper_id, audio, model)
        if not self._watching:
            self._watching = True
            self.app.page.run_task(self._watch_job, paper_id)
        self.app.rerender()

    def _clear_segments(self, paper: dict[str, Any]) -> None:
        def run() -> None:
            try:
                removed = self.library.clear_segments(paper)
            except OSError as exc:
                self.app.notify(f"删除失败：{exc}", "error")
                return
            self._items = []
            self._document = None
            self._playing_id = None
            self._playing_range = None
            self._stale_reason = None
            self.app.notify("切分已删除，可以重新分析或手动切分。" if removed else "这套试卷还没有切分缓存。", "success")
            self.app.rerender()

        if not self._items:
            self.app.notify("这套试卷还没有切分缓存。", "info")
            return
        self.app.confirm(
            "删除这套试卷的切分？",
            "只删除 listening_segments.json，试卷和音频都保留，之后可以重新分析。",
            confirm_label="删除切分",
            danger=True,
            on_confirm=run,
        )

    def _delete_paper(self, paper: dict[str, Any]) -> None:
        meta = paper.get("paper", {})
        paper_id = meta.get("id") or ""
        title = meta.get("title") or "这套试卷"

        def run() -> None:
            self._release_audio()
            self.library.delete_imported(paper_id)
            self._paper_id = None
            self._items = []
            self._document = None
            self._playing_id = None
            self._stale_reason = None
            self.app.notify("试卷已删除。", "success")
            self.app.rerender()

        self.app.confirm(
            f"删除「{title}」？",
            "会删除整套试卷目录（含听力音频和切分结果），不可撤销。",
            confirm_label="删除试卷",
            danger=True,
            on_confirm=run,
        )

    def _cancel_analysis(self, paper: dict[str, Any]) -> None:
        paper_id = paper.get("paper", {}).get("id") or ""
        self.app.listening.cancel(paper_id)
        self.app.notify("已请求取消，正在收尾…", "info")

    async def _watch_job(self, paper_id: str) -> None:
        service = self.app.listening
        try:
            while True:
                job = service.job(paper_id)
                if job is None:
                    break
                self._paint_progress(job)
                if job.state != STATE_RUNNING:
                    break
                await asyncio.sleep(0.3)
            job = service.job(paper_id)
            if job is None:
                return
            if job.state == STATE_DONE and job.document is not None:
                paper = self.library.get(paper_id)
                if paper is not None:
                    self.library.save_segments(paper, job.document, edited=False)
                    self._load_items(paper)
                    self.app.notify(f"切分完成，共 {len(self._items)} 段。", "success")
            elif job.state == STATE_CANCELLED:
                self.app.notify("分析已取消，没有写入任何结果。", "info")
            else:
                self.app.notify(f"分析失败：{job.error or '未知错误'}", "error")
            service.forget(paper_id)
        finally:
            self._watching = False
            self.app.rerender()

    def _paint_progress(self, job) -> None:
        try:
            percent = float(job.progress.get("percent", 0) or 0)
        except (TypeError, ValueError):
            percent = 0.0
        if self._progress_bar is not None:
            self._progress_bar.value = min(1.0, max(0.0, percent / 100.0))
            try:
                self._progress_bar.update()
            except Exception:
                pass
        if self._progress_text is not None:
            self._progress_text.value = job.progress.get("message", "分析中…")
            try:
                self._progress_text.update()
            except Exception:
                pass

    # -------------------------------------------------------------------- edits
    def _manual_item(self, paper: dict[str, Any]) -> None:
        if self._items:
            return
        audio = self._ensure_audio(paper)
        if audio is None:
            self.app.notify("这套试卷没有音频文件。", "warning")
            return
        duration = self._duration or 600.0
        self._items = [
            {
                "id": "",
                "index": 0,
                "label": "第 1 段",
                "kind": "unknown",
                "start": 0.0,
                "end": max(20.0, min(duration, 600.0)),
                "question_start": None,
                "question_end": None,
                "source": "manual",
                "lines": [],
            }
        ]
        self._persist(paper)
        self.app.notify("已新建一段。边听边用「设为起点 / 设为终点」把边界调准。", "success")
        self.app.rerender()

    def _use_playhead(self, item: dict[str, Any], edge: str) -> None:
        paper = self._current_paper()
        if paper is None:
            return
        position = self._last_position
        if position <= 0.01:
            self.app.notify("先播放到想要的位置，再点这个按钮。", "info")
            return
        index = self._item_position(item.get("id"))
        if index < 0:
            return
        updated = set_start(self._items, index, position) if edge == "start" else set_end(self._items, index, position)
        if updated == self._items:
            self.app.notify("这个位置不合法（会和相邻条目重叠或太短）。", "warning")
            return
        self._items = updated
        self._persist(paper)
        self.app.rerender()

    def _split(self, item: dict[str, Any]) -> None:
        paper = self._current_paper()
        if paper is None:
            return
        index = self._item_position(item.get("id"))
        if index < 0:
            return
        inside = item["start"] < self._last_position < item["end"]
        at = self._last_position if inside else (item["start"] + item["end"]) / 2
        updated = split_item_at(self._items, index, at)
        if updated is None:
            self.app.notify("分割点必须落在条目内部。", "warning")
            return
        self._items = updated
        self._persist(paper)
        self.app.rerender()

    def _merge(self, item: dict[str, Any]) -> None:
        paper = self._current_paper()
        if paper is None:
            return
        index = self._item_position(item.get("id"))
        if index < 0 or index >= len(self._items) - 1:
            self.app.notify("已经是最后一条，没有可合并的下一条。", "info")
            return
        self._items = merge_with_next(self._items, index)
        self._persist(paper)
        self.app.rerender()

    def _delete(self, item: dict[str, Any]) -> None:
        paper = self._current_paper()
        if paper is None:
            return

        def remove() -> None:
            index = self._item_position(item.get("id"))
            if index < 0:
                return
            self._items = delete_item(self._items, index)
            if self._playing_id == item.get("id"):
                self._playing_id = None
                self._playing_range = None
            self._persist(paper)
            self.app.rerender()

        self.app.confirm(
            f"删除「{item['label']}」？",
            "只删除这个精听条目，不会动音频文件；可以重新分析找回。",
            confirm_label="删除",
            danger=True,
            on_confirm=remove,
        )

    def _rename(self, item: dict[str, Any]) -> None:
        paper = self._current_paper()
        if paper is None:
            return

        def apply(value: str) -> None:
            index = self._item_position(item.get("id"))
            if index < 0 or not value.strip():
                return
            self._items = rename_item(self._items, index, value)
            self._persist(paper)
            self.app.rerender()

        self._prompt("重命名条目", item["label"], apply)

    def _prompt(self, title: str, initial: str, on_submit) -> None:
        field = ft.TextField(value=initial, autofocus=True, dense=True)

        def submit(_e=None) -> None:
            self.app.page.pop_dialog()
            on_submit(field.value or "")

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=ft.Colors.with_opacity(0.97, WHITE),
            shape=ft.RoundedRectangleBorder(radius=22),
            title=ft.Text(title, size=17, weight=ft.FontWeight.W_700, color=INK),
            content=ft.Container(width=340, content=field),
            actions=[
                action_button(
                    "取消",
                    variant="secondary",
                    height=38,
                    font_size=12,
                    on_click=lambda: self.app.page.pop_dialog(),
                ),
                action_button("保存", height=38, font_size=12, on_click=submit),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.app.page.show_dialog(dialog)

    def _persist(self, paper: dict[str, Any]) -> None:
        errors = validate(self._items)
        if errors:
            self.app.notify(errors[0], "error")
            return
        meta = self._document or {}
        audio = self.library.audio_path(paper)
        document = build_document(
            paper_id=paper.get("paper", {}).get("id") or "",
            audio=str(meta.get("audio") or (audio.name if audio else "")),
            audio_sha1=str(meta.get("audio_sha1", "")),
            duration_sec=float(meta.get("duration_sec", self._duration) or 0.0),
            engine=dict(meta.get("engine") or {}),
            items=self._items,
        )
        if meta.get("created_at"):
            document["created_at"] = meta["created_at"]
        try:
            self.library.save_segments(paper, document)
            self._document = document
        except (OSError, ValueError) as exc:
            self.app.notify(f"保存失败：{exc}", "error")
