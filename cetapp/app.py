from __future__ import annotations

import asyncio
import os
import traceback
from typing import Any

import flet as ft

from . import APP_TITLE, APP_VERSION
from . import theme as theme_sys
from .ai_agent import AIAgentClient, AIAgentConfig, all_preset_models, provider_preset_models
from .paperlib import PaperLibrary, paper_questions
from .questions import CATEGORY_LABELS, load_question_bank
from .scoring import score_line
from .store import Store
from .theme import (
    DANGER,
    DANGER_BG,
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
    SURFACE_2,
    TEAL,
    TEAL_DARK,
    TEAL_LIGHT,
    WARNING,
    WARNING_BG,
    WHITE,
    action_button,
    body,
    divider,
    eyebrow,
    glass_card,
    heading,
    icon_box,
    nav_item,
    pill,
    DIALOG_BG,
)
from .listening_jobs import ListeningService
from .utils import fmt_score, full_date, percent


class CETApp:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.questions = load_question_bank()
        self.question_by_id = {q["id"]: q for q in self.questions}
        self.store = Store()
        self.apply_appearance(initial=True)
        self.library = PaperLibrary(self.store.path.parent)
        self.listening = ListeningService(self.store.path.parent)
        self.ai = AIAgentClient(self.store.path.parent / "ai_config.json")
        self.route = "home"
        self._selection_seq = 0
        self.file_picker = ft.FilePicker()
        self.current_view: Any = None
        self.last_result: dict[str, Any] | None = None
        self._compact_nav = False
        self._content_width = 1240
        self.topbar_host: ft.Container | None = None
        self._configure_page()
        self.root = ft.Stack(expand=True, controls=[])
        self.page.add(self.root)
        self.navigate(os.getenv("CET_START_ROUTE") or "home")
        self.page.run_task(self._style_window)
        self.sync_trash_filter()
        self._handle_expired_session()
        self._merge_teleagent_scores()
        self.page.run_task(self._watchdog_loop)

    async def _style_window(self) -> None:
        """让 Windows 标题栏按钮跟随当前主题（浅色/深色）。"""
        if os.name != "nt":
            return
        try:
            import asyncio

            await asyncio.sleep(1.2)
            hwnd = self._find_own_window()
            if not hwnd:
                await asyncio.sleep(1.5)
                hwnd = self._find_own_window()
            if not hwnd:
                return
            self._set_caption_dark(hwnd, theme_sys.is_dark())
        except Exception:
            pass

    def _find_own_window(self) -> int:
        """按进程 ID 枚举本进程的可见顶层窗口（比标题匹配可靠）。"""
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            own_pid = os.getpid()
            found = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            def _cb(hwnd: int, _lparam: int) -> bool:
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == own_pid:
                    found.append(int(hwnd))
                return True

            user32.EnumWindows(_cb, 0)
            return found[0] if found else 0
        except Exception:
            return 0

    @staticmethod
    def _set_caption_dark(hwnd: int, dark: bool) -> None:
        try:
            import ctypes

            enabled = ctypes.c_int(1 if dark else 0)
            for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
                result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)
                )
                if result == 0:
                    break
        except Exception:
            pass

    def _cursor_pos_logical(self) -> tuple[float, float]:
        """当前鼠标在窗口内的逻辑坐标（划词小窗定位用）。

        Win32 GetCursorPos → ScreenToClient → 除以 DPI 缩放；非 Windows 或
        探测失败时退回窗口中部（小窗仍可用，只是不贴鼠标）。
        """
        mid = (max(320.0, float(self.page.width or 900) / 2), max(200.0, float(self.page.height or 600) / 3))
        if os.name != "nt":
            return mid
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            pt = wintypes.POINT()
            if not user32.GetCursorPos(ctypes.byref(pt)):
                return mid
            hwnd = self._find_own_window()
            if not hwnd or not user32.ScreenToClient(hwnd, ctypes.byref(pt)):
                # 窗口定位失败：用窗口位置把全局坐标折算到窗口内
                wl, wt = self.page.window.left or 0, self.page.window.top or 0
                try:
                    scale = float(self.page.window.scale or 1.0) or 1.0
                except Exception:
                    scale = 1.0
                return (pt.x - wl) / scale, (pt.y - wt) / scale
            try:
                dpi = int(user32.GetDpiForWindow(hwnd))
                scale = dpi / 96.0 if dpi else 1.0
            except Exception:
                scale = 1.0
            return pt.x / scale, pt.y / scale
        except Exception:
            return mid

    def _hide_word_popup(self) -> None:
        """v1.4.1：卡片与全屏屏障一起隐藏（点空白 / 划新词 / 手动关闭共用入口）。"""
        card = getattr(self, "_word_popup", None)
        barrier = getattr(self, "_word_popup_barrier", None)
        if card is None and barrier is None:
            return
        if card is not None:
            card.visible = False
        if barrier is not None:
            barrier.visible = False
        try:
            self.page.update()
        except Exception:
            pass

    def _show_word_popup_at_cursor(self, content: ft.Control, *, width: float = 336) -> None:
        """v1.4.0：划词翻译小窗——显示在鼠标附近的 overlay 浮层。

        v1.4.1：卡片下垫一层全屏透明屏障，点击卡片外任意空白处即关闭；
        屏障先 append（z 序在下），卡片后 append（在上），点击穿透互不干扰。
        """
        barrier = getattr(self, "_word_popup_barrier", None)
        if barrier is None:
            barrier = ft.Container(
                visible=False,
                on_click=lambda _e: self._hide_word_popup(),
            )
            self._word_popup_barrier = barrier
            self.page.overlay.append(barrier)
        card = getattr(self, "_word_popup", None)
        if card is None:
            card = ft.Container(
                left=40,
                top=40,
                visible=False,
                animate=ft.Animation(120, ft.AnimationCurve.EASE_OUT),
            )
            self._word_popup = card
            self.page.overlay.append(card)
        card.content = content
        card.width = width
        try:
            bar_w = float(self.page.width or 1200)
            bar_h = float(self.page.height or 800)
        except Exception:
            bar_w, bar_h = 1200.0, 800.0
        barrier.left, barrier.top = 0, 0
        barrier.width, barrier.height = bar_w, bar_h
        try:
            pop_h = 224.0
            x, y = self._cursor_pos_logical()
            page_w = float(self.page.width or 900)
            page_h = float(self.page.height or 600)
            x = min(max(10.0, x + 14), max(10.0, page_w - width - 10))
            y = min(max(10.0, y + 18), max(10.0, page_h - pop_h - 10))
        except Exception:
            x, y = 40.0, 40.0
        card.left = x
        card.top = y
        barrier.visible = True
        card.visible = True
        try:
            self.page.update()
        except Exception:
            pass

    def apply_appearance(self, *, initial: bool = False) -> None:
        """把 store 里的外观设置应用到全应用（运行时换肤，无需重启）。"""
        settings = self.store.settings() if hasattr(self, "store") else {}
        theme_sys.apply(
            appearance=settings.get("appearance", "light"),
            render_mode=settings.get("render_mode", "glass"),
            accent=settings.get("accent", "blue"),
            font_family=settings.get("font_family", ""),
            font_scale=settings.get("font_scale", 1.0),
            surface=settings.get("surface", 1.0),
            glass_opacity=settings.get("glass_opacity", 58.0),
            glass_blur=settings.get("glass_blur", 18.0),
            glass_radius=settings.get("glass_radius", 32.0),
            glass_contrast=settings.get("glass_contrast", 82.0),
            glass_border_width=settings.get("glass_border_width", 1.0),
            glass_border_opacity=settings.get("glass_border_opacity", 35.0),
            solid_preset=settings.get("solid_preset", "black"),
            solid_bg=settings.get("solid_bg", "#000000"),
            solid_bg_opacity=settings.get("solid_bg_opacity", 100.0),
            solid_text=settings.get("solid_text", "#FFFFFF"),
            solid_text_opacity=settings.get("solid_text_opacity", 100.0),
            solid_text_contrast=settings.get("solid_text_contrast", 100.0),
            bg_image=settings.get("bg_image", ""),
            bg_image_fit=settings.get("bg_image_fit", "cover"),
            bg_image_blur=settings.get("bg_image_blur", 0),
            bg_image_dim=settings.get("bg_image_dim", 1.0),
        )
        try:
            self.page.theme_mode = theme_sys.appearance_theme_mode()
            self.page.theme = theme_sys.build_flet_theme()
            self.page.bgcolor = theme_sys.APP_BG
            self.page.window.bgcolor = theme_sys.APP_BG
        except Exception:
            pass
        if not initial:
            self.page.run_task(self._style_window)
            try:
                self.render()
            except Exception:
                pass

    def sync_trash_filter(self) -> None:
        """回收站与试卷库对齐：软删除的试卷不再出现在任何列表。"""
        try:
            from .recycle import purged_paper_ids

            PaperLibrary.set_trash_filter(purged_paper_ids(self.store.path.parent))
            self.library.reload()
        except Exception:
            traceback.print_exc()

    async def _watchdog_loop(self) -> None:
        """Global guard: exams expire even when the user is not on the exam page."""
        await asyncio.sleep(2.0)
        while True:
            try:
                session = self.store.active_exam
                if session and self.route != "exam":
                    from .exam_service import finalize_exam, finalize_paper_exam
                    from .scoring import remaining_seconds

                    if remaining_seconds(session) <= 0:
                        if session.get("paper_id"):
                            paper = self.library.get(session["paper_id"])
                            if not paper:
                                await asyncio.sleep(3.0)
                                continue
                            record = finalize_paper_exam(
                                self.store,
                                paper,
                                session,
                                completed_by="timeout",
                            )
                        else:
                            record = finalize_exam(
                                self.store,
                                self.questions,
                                session,
                                completed_by="timeout",
                            )
                        self.last_result = record
                        try:
                            self.page.pop_dialog()
                        except Exception:
                            pass
                        self.navigate("result", record=record)
                        self.notify("考试时间到，系统已自动交卷。", "warning")
            except Exception:
                traceback.print_exc()
            await asyncio.sleep(3.0)

    def _merge_teleagent_scores(self) -> None:
        """启动时合并 TeleAgent 桥接结果（评分回填 + 解析试卷入库）。"""
        try:
            from .skill_bridge import merge_pending_done

            n_scores, n_papers, papers = merge_pending_done(
                self.store, self.library, self.store.path.parent
            )
            if n_papers:
                titles = "、".join(
                    str(p.get("paper", {}).get("title", "")) for p in papers[:3]
                )
                self.notify(f"已合并 {n_papers} 套 TeleAgent 解析试卷：{titles}", "success")
            elif n_scores:
                self.notify(f"已回填 {n_scores} 条 TeleAgent 写作/翻译评分。", "success")
        except Exception:
            traceback.print_exc()

    def _handle_expired_session(self) -> None:
        session = self.store.active_exam
        if not session:
            return
        from .exam_service import finalize_exam, finalize_paper_exam
        from .scoring import remaining_seconds

        if remaining_seconds(session) > 0:
            return
        try:
            if session.get("paper_id"):
                paper = self.library.get(session["paper_id"])
                if not paper:
                    return
                record = finalize_paper_exam(
                    self.store,
                    paper,
                    session,
                    completed_by="timeout",
                )
            else:
                record = finalize_exam(
                    self.store,
                    self.questions,
                    session,
                    completed_by="timeout",
                )
            self.last_result = record
            self.navigate("result", record=record)
            self.notify("上次考试已超时，系统已自动交卷。", "warning")
        except Exception:
            traceback.print_exc()

    # ------------------------------------------------------------------ page
    def _configure_page(self) -> None:
        self.page.title = APP_TITLE
        self.page.bgcolor = theme_sys.APP_BG
        self.page.padding = 0
        self.page.spacing = 0
        self.page.theme_mode = theme_sys.appearance_theme_mode()
        self.page.theme = theme_sys.build_flet_theme()
        self.page.window.width = 1200
        self.page.window.height = 820
        self.page.window.min_width = 380
        self.page.window.min_height = 620
        self.page.window.bgcolor = theme_sys.APP_BG
        self.page.on_close = self._on_close
        self.page.on_error = self._on_error
        self.page.on_resize = self._on_resize
        self.page.services.append(self.file_picker)

    # --------------------------------------------------------------- routing
    def navigate(self, route: str, **kwargs: Any) -> None:
        if self.current_view is not None and hasattr(self.current_view, "on_leave"):
            try:
                self.current_view.on_leave()
            except Exception:
                traceback.print_exc()
        self.route = route
        try:
            if route == "home":
                from .views.dashboard import DashboardView

                view = DashboardView(self)
            elif route == "exam":
                from .views.paper_exam import PaperExamView

                view = PaperExamView(self)
            elif route in ("practice", "wordbook", "wrongbook", "dictionary"):
                # v1.3.0：三栏合并为「学习」页；v1.4.0 增「查词」分段
                from .views.study import StudyView

                view = StudyView(self, initial=route, category=kwargs.get("category"))
            elif route == "notes":
                from .views.reports import ReportsView

                view = ReportsView(self, initial="notes")
            elif route == "history":
                from .views.reports import ReportsView

                view = ReportsView(self, initial="history")
            elif route == "wordbook":
                from .views.wordbook import WordbookView

                view = WordbookView(self)
            elif route == "drill":
                from .views.listen_drill import ListenDrillView

                view = ListenDrillView(self)
            elif route == "import":
                from .views.import_paper import ImportPaperView

                view = ImportPaperView(self)
            elif route == "settings":
                from .views.settings import SettingsView

                view = SettingsView(self)
            elif route == "result":
                from .views.result import ResultView

                record = kwargs.get("record") or self.last_result
                if not record:
                    view = DashboardView(self)
                    self.route = "home"
                else:
                    self.last_result = record
                    view = ResultView(self, record)
            else:
                from .views.dashboard import DashboardView

                view = DashboardView(self)
                self.route = "home"
        except Exception:
            traceback.print_exc()
            self._fatal_view()
            return
        self.current_view = view
        self.render()

    def render(self) -> None:
        if self.current_view is None:
            return
        control = self.current_view.build()
        full_screen = bool(getattr(self.current_view, "full_screen", False))
        try:
            page_width = float(self.page.width or 0)
        except Exception:
            page_width = 0
        self._compact_nav = page_width < 760
        # iOS-like reading width: do not let 2K/4K screens stretch cards into
        # vast empty slabs. The shell stays comfortably wide on 1080p and
        # collapses to the available width on smaller windows.
        self._content_width = max(320, min(1240, int(page_width - 40))) if page_width else 1240
        if full_screen:
            self.topbar_host = None
            shell: ft.Control = ft.SafeArea(content=control, expand=True)
        else:
            body_column = ft.Column(
                [control],
                scroll=ft.ScrollMode.AUTO,
                expand=True,
                spacing=0,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            )
            self.topbar_host = ft.Container(
                content=ft.Row(
                    [ft.Container(content=self._topbar(), width=self._content_width)],
                    alignment=ft.MainAxisAlignment.CENTER,
                )
            )
            shell = ft.SafeArea(
                content=ft.Container(
                    content=ft.Column(
                        [
                            self.topbar_host,
                            ft.Row(
                                [
                                    ft.Container(
                                        content=body_column,
                                        width=self._content_width,
                                        padding=ft.Padding.only(top=10),
                                    )
                                ],
                                alignment=ft.MainAxisAlignment.CENTER,
                                expand=True,
                            ),
                        ],
                        expand=True,
                        spacing=0,
                    ),
                    padding=ft.Padding.symmetric(horizontal=18, vertical=10),
                    expand=True,
                ),
                expand=True,
                minimum_padding=0,
            )
        self.root.controls = [theme_sys.background(), shell]
        self.page.update()

    def _on_resize(self, _e=None) -> None:
        try:
            width = float(self.page.width or 0)
        except Exception:
            return
        compact = width < 760
        new_content_width = max(320, min(1240, int(width - 40))) if width else 1240
        if abs(new_content_width - self._content_width) > 24:
            self._content_width = new_content_width
            if self.current_view is not None and hasattr(self.current_view, "on_window_resize"):
                try:
                    self.current_view.on_window_resize(width)
                except Exception:
                    traceback.print_exc()
            try:
                self.render()
                return
            except Exception:
                traceback.print_exc()
        if self.topbar_host is not None and compact != self._compact_nav:
            self._compact_nav = compact
            try:
                self.topbar_host.content = ft.Row(
                    [ft.Container(content=self._topbar(), width=self._content_width)],
                    alignment=ft.MainAxisAlignment.CENTER,
                )
                self.page.update()
            except Exception:
                traceback.print_exc()
        if self.current_view is not None and hasattr(self.current_view, "on_window_resize"):
            try:
                self.current_view.on_window_resize(width)
            except Exception:
                traceback.print_exc()

    def library_questions(self, paper: dict[str, Any]) -> list[dict[str, Any]]:
        return paper_questions(paper)

    def find_question(self, qid: str) -> dict[str, Any] | None:
        for q in self.questions:
            if q["id"] == qid:
                return q
        return self.library.get_by_question_id(qid)

    def rerender(self) -> None:
        """Rebuild the current view after external state changes."""
        self.render()

    # ----------------------------------------------------------------- topbar
    def _topbar(self) -> ft.Control:
        active = self.route
        compact = self._compact_nav
        brand_items: list[ft.Control] = [
            ft.Container(
                width=32,
                height=32,
                border_radius=9,
                bgcolor=ft.Colors.with_opacity(0.14, TEAL),
                alignment=ft.Alignment(0, 0),
                content=ft.Text("C", size=15, weight=ft.FontWeight.W_800, color=TEAL),
            )
        ]
        if not compact:
            brand_items.append(
                ft.Column(
                    [
                        ft.Text("CET·LAB", size=12.5, weight=ft.FontWeight.W_800, color=INK, no_wrap=True),
                    ],
                    spacing=0,
                )
            )
        brand = ft.Container(
            content=ft.Row(
                brand_items,
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.symmetric(horizontal=8, vertical=5),
            border_radius=12,
            on_click=lambda _e: self.navigate("home"),
            tooltip="返回首页",
        )
        # v1.3.0 导航合并：刷题/单词/错题 → 学习；报告/成绩 → 报告；AI → 设置
        study_active = active in ("practice", "wordbook", "wrongbook")
        reports_active = active in ("notes", "history")
        nav = ft.Row(
            [
                nav_item("模考", ft.Icons.TIMER_ROUNDED, active == "exam", lambda: self.navigate("exam"), compact=compact),
                nav_item("学习", ft.Icons.EDIT_NOTE_ROUNDED, study_active, lambda: self.navigate("practice"), compact=compact),
                nav_item("精听", ft.Icons.HEADPHONES_ROUNDED, active == "drill", lambda: self.navigate("drill"), compact=compact),
                nav_item("报告", ft.Icons.ARTICLE_ROUNDED, reports_active, lambda: self.navigate("notes"), compact=compact),
                nav_item("设置", ft.Icons.SETTINGS_ROUNDED, active == "settings", lambda: self.navigate("settings"), compact=compact),
            ],
            spacing=2,
            scroll=ft.ScrollMode.AUTO,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        status_items: list[ft.Control] = [
            ft.Container(width=6, height=6, border_radius=3, bgcolor=SUCCESS)
        ]
        if not compact:
            status_items.append(ft.Text("本地保存", size=11, color=MUTED, no_wrap=True))
        return glass_card(
            ft.Row(
                [
                    brand,
                    ft.Container(
                        content=nav,
                        expand=True,
                        alignment=ft.Alignment(1, 0),
                    ),
                    ft.Container(
                        content=ft.Row(
                            status_items,
                            spacing=5,
                            tight=True,
                        ),
                        padding=ft.Padding.only(left=6, right=3),
                        tooltip="所有数据保存在本地 JSON",
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=4,
            ),
            padding=ft.Padding.symmetric(horizontal=9, vertical=7),
            radius=16,
            fill=1.0,
        )

    # -------------------------------------------------------------- feedback
    def notify(self, message: str, tone: str = "info") -> None:
        tones = {
            "info": (ft.Icons.INFO_OUTLINE_ROUNDED, SKY, INK),
            "success": (ft.Icons.CHECK_CIRCLE_ROUNDED, SUCCESS_BG, SUCCESS),
            "warning": (ft.Icons.LIGHTBULB_ROUNDED, WARNING_BG, WARNING),
            "error": (ft.Icons.ERROR_OUTLINE_ROUNDED, DANGER_BG, DANGER),
        }
        icon, bg, fg = tones.get(tone, tones["info"])
        snack = ft.SnackBar(
            content=ft.Row(
                [
                    ft.Icon(icon, size=18, color=fg),
                    ft.Text(message, size=12.5, color=INK, weight=ft.FontWeight.W_500),
                ],
                spacing=8,
            ),
            bgcolor=bg,
            duration=2600,
            behavior=ft.SnackBarBehavior.FLOATING,
            margin=ft.Margin.only(left=18, right=18, bottom=16),
            shape=ft.RoundedRectangleBorder(radius=14),
            show_close_icon=False,
        )
        self.page.show_dialog(snack)

    def _dialog_width(self, preferred: int = 420) -> int:
        try:
            return max(280, min(preferred, int(self.page.width) - 90))
        except Exception:
            return preferred

    def confirm(
        self,
        title: str,
        message: str,
        *,
        confirm_label: str = "确认",
        cancel_label: str = "取消",
        danger: bool = False,
        on_confirm=None,
    ) -> None:
        def close() -> None:
            self.page.pop_dialog()

        def accept(_e=None) -> None:
            self.page.pop_dialog()
            if on_confirm:
                on_confirm()

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Column(
                [
                    icon_box(
                        ft.Icons.ERROR_OUTLINE_ROUNDED if danger else ft.Icons.HELP_OUTLINE_ROUNDED,
                        color=DANGER if danger else TEAL,
                        bg=DANGER_BG if danger else TEAL_LIGHT,
                        size=42,
                        icon_size=21,
                        radius=13,
                    ),
                    ft.Text(title, size=19, weight=ft.FontWeight.W_700, color=INK),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self._dialog_width(390),
                content=ft.Text(message, size=13, color=MUTED, style=ft.TextStyle(height=1.6)),
            ),
            actions=[
                action_button(
                    cancel_label,
                    variant="secondary",
                    height=40,
                    font_size=12.5,
                    on_click=close,
                ),
                action_button(
                    confirm_label,
                    variant="danger" if danger else "primary",
                    height=40,
                    font_size=12.5,
                    on_click=accept,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _delete_paper_soft_or_hard(self, paper: dict[str, Any]) -> None:
        """v1.3.0：试卷删除优先进回收站（可在设置里恢复）。"""
        pid = paper.get("paper", {}).get("id", "")
        title = paper.get("paper", {}).get("title", "")
        if not pid:
            return
        if bool(self.store.settings_get("recycle_enabled", True)) and not paper.get("_builtin"):
            try:
                from .recycle import put as bin_put

                bin_put(
                    self.store.path.parent,
                    kind="paper",
                    item_id=pid,
                    title=title or pid,
                    payload={"title": title, "id": pid},
                )
                self.sync_trash_filter()
                self.notify(f"已移入回收站：{title or pid}（可在设置里恢复）", "info")
            except Exception:
                traceback.print_exc()
                self.library.delete_imported(pid)
                self.notify(f"已删除试卷：{title}", "success")
        else:
            self.library.delete_imported(pid)
            self.notify(f"已删除试卷：{title}", "success")
        self.render()

    def show_history_detail(self, record: dict[str, Any]) -> None:
        sections = record.get("sections", {}) or {}
        rows = []
        meta = []
        if "writing" in sections:
            meta.append(("writing", "写作"))
        meta.extend([("listening", "听力"), ("reading", "阅读"), ("translation", "翻译")])
        for category, label in meta:
            rows.append(
                ft.Row(
                    [
                        ft.Text(label, size=12, color=MUTED),
                        ft.Container(expand=True),
                        ft.Text(
                            fmt_score(sections.get(category, 0)),
                            size=14,
                            weight=ft.FontWeight.W_700,
                            color=INK,
                        ),
                    ]
                )
            )
        content = ft.Container(
            width=self._dialog_width(430),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Column(
                                [
                                    ft.Text("总分", size=11.5, color=FAINT),
                                    ft.Text(fmt_score(record.get("score", 0)), size=34, weight=ft.FontWeight.W_800, color=TEAL_DARK),
                                ],
                                spacing=0,
                            ),
                            ft.Container(expand=True),
                            pill(record.get("level", "CET-4"), bg=SKY, fg=INK_SOFT),
                            pill("自动交卷" if record.get("completed_by") == "timeout" else "手动交卷", bg=TEAL_LIGHT, fg=TEAL_DARK, size=11),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Text(
                        record.get("paper_title") or full_date(record.get("completed_at", "")),
                        size=11,
                        color=FAINT,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    divider(),
                    ft.Row(
                        [
                            ft.Column([ft.Text("正确率", size=11.5, color=FAINT), ft.Text(percent(record.get("accuracy", 0)), size=16, weight=ft.FontWeight.W_700, color=INK)], spacing=1, expand=True),
                            ft.Column([ft.Text("答对", size=11.5, color=FAINT), ft.Text(f"{record.get('correct', 0)} / {record.get('total', 45)}", size=16, weight=ft.FontWeight.W_700, color=INK)], spacing=1, expand=True),
                            ft.Column([ft.Text("用时", size=11.5, color=FAINT), ft.Text(f"{int(record.get('duration_sec', 0)) // 60} 分钟", size=16, weight=ft.FontWeight.W_700, color=INK)], spacing=1, expand=True),
                        ],
                        spacing=10,
                    ),
                    divider(),
                    ft.Column(rows, spacing=8),
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.Icon(ft.Icons.BOOKMARK_ROUNDED, size=16, color=DANGER),
                                ft.Text("本次错题已自动加入错题本", size=11.5, color=DANGER),
                            ],
                            spacing=7,
                        ),
                        padding=11,
                        border_radius=12,
                        bgcolor=DANGER_BG,
                    ),
                ],
                spacing=12,
            ),
        )
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Text("成绩详情", size=19, weight=ft.FontWeight.W_700, color=INK),
            content=content,
            actions=[
                action_button(
                    "关闭",
                    variant="secondary",
                    height=40,
                    font_size=12.5,
                    on_click=lambda: self.page.pop_dialog(),
                )
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    # ---------------------------------------------------------- AI features
    _MODEL_MANUAL_KEY = "__manual__"

    def show_ai_settings(self) -> None:
        cfg = self.ai.load_config()
        state: dict[str, Any] = {
            "model": cfg.model,
            # v1.4.1：默认直接给全量预设下拉（不再按 URL 决定）；手动输入由用户显式选择
            "manual": False,
            "preset": [],  # list[(模型名, 服务商标注)]
            "fetched": False,
            "fetch_url": "",
        }
        base = ft.TextField(
            label="Base URL",
            value=cfg.base_url,
            hint_text="https://api-maas.teleai.com.cn/v1 或 https://api.deepseek.com/v1",
            border_radius=12,
            filled=True,
            bgcolor=SURFACE_2,
            border_color=LINE,
            focused_border_color=TEAL,
            color=INK,
            text_size=12,
            on_blur=lambda _e: _rebuild_model_area(True),
            on_submit=lambda _e: _rebuild_model_area(True),
        )
        api_key = ft.TextField(
            label="API Key",
            value=cfg.api_key,
            password=True,
            can_reveal_password=True,
            border_radius=12,
            filled=True,
            bgcolor=SURFACE_2,
            border_color=LINE,
            focused_border_color=TEAL,
            color=INK,
            text_size=12,
        )
        enabled = ft.Switch(value=cfg.enabled, active_color=TEAL, label="启用 AI")
        model_area = ft.Container()

        def _remember_model(value: str) -> None:
            state["model"] = (value or "").strip()

        def _make_model_field(hint: str) -> ft.TextField:
            return ft.TextField(
                label="模型",
                value=state["model"],
                hint_text=hint,
                border_radius=12,
                filled=True,
                bgcolor=SURFACE_2,
                border_color=LINE,
                focused_border_color=TEAL,
                color=INK,
                text_size=12,
                on_change=lambda e: _remember_model(e.control.value),
                on_submit=lambda e: _remember_model(e.control.value),
            )

        def _on_model_select(event) -> None:
            value = str(getattr(event.control, "value", None) or "")
            if value == self._MODEL_MANUAL_KEY:
                state["manual"] = True
                _rebuild_model_area(True)
                return
            _remember_model(value)

        def _make_model_dropdown(options: list) -> ft.Control:
            items = [(m, label) for m, label in options if m]
            if state["model"] and state["model"] not in [m for m, _ in items]:
                items = [(state["model"], "当前配置")] + items
            dropdown = ft.Dropdown(
                label="模型（预设下拉，也可手动输入）",
                value=state["model"] or None,
                options=[
                    ft.DropdownOption(key=m, text=(f"{m} · {label}" if label else m))
                    for m, label in items
                ]
                + [ft.DropdownOption(key=self._MODEL_MANUAL_KEY, text="手动输入…")],
                border_radius=12,
                filled=True,
                bgcolor=SURFACE_2,
                border_color=LINE,
                focused_border_color=TEAL,
                color=INK,
                text_size=12,
                on_select=_on_model_select,
            )
            return ft.Column(
                [
                    dropdown,
                    ft.Text("常用服务商模型都在这里；没有的选「手动输入…」，或点「在线获取模型列表」按当前地址拉取。", size=10.5, color=FAINT),
                ],
                spacing=4,
                tight=True,
            )

        def _merge_preset(url: str) -> list:
            """全量预设合集；URL 命中的服务商模型排前（v1.4.1：不再因未命中回退手动）。"""
            label_map = dict(all_preset_models())
            ranked: list[tuple[str, str]] = []
            seen: set[str] = set()
            for m in (provider_preset_models(url) or []):
                ranked.append((m, label_map.get(m, "")))
                seen.add(m)
            for m, label in all_preset_models():
                if m not in seen:
                    ranked.append((m, label))
            return ranked

        def _rebuild_model_area(update: bool = False) -> None:
            """重建模型选择区：默认全量预设下拉，用户选择「手动输入…」后为输入框。"""
            url = (base.value or "").strip()
            if state["fetched"] and state["fetch_url"] == url:
                preset = state["preset"]
            else:
                preset = _merge_preset(url)
            state["preset"] = preset
            if state["manual"]:
                model_area.content = _make_model_field(
                    "填服务商文档里的模型名，或点「在线获取模型列表」"
                )
            else:
                model_area.content = _make_model_dropdown(preset)
            if update:
                try:
                    self.page.update()
                except Exception:
                    pass

        def fetch_models(_e=None) -> None:
            """在线拉取 {base}/models（OpenAI 兼容）作为模型预设列表。"""
            async def run_fetch() -> None:
                try:
                    names = await self.ai.list_models(
                        (base.value or "").strip(),
                        (api_key.value or "").strip(),
                    )
                except Exception as exc:
                    self.notify(f"获取模型列表失败：{exc}", "error")
                    return
                if not names:
                    self.notify("接口未返回任何模型，请手动填写。", "warning")
                    return
                state["preset"] = [(n, "") for n in names]
                state["fetched"] = True
                state["fetch_url"] = (base.value or "").strip()
                state["manual"] = False
                _rebuild_model_area(True)
                self.notify(f"已获取 {len(names)} 个模型，下拉选择即可。", "success")

            self.page.run_task(run_fetch)

        _rebuild_model_area()  # 对话框打开前完成初建

        def save() -> None:
            new_cfg = AIAgentConfig(
                enabled=bool(enabled.value),
                base_url=(base.value or "").strip() or "https://api.deepseek.com/v1",
                api_key=(api_key.value or "").strip(),
                model=(state["model"] or "").strip() or cfg.model or "deepseek-chat",
                timeout=cfg.timeout,
                temperature=cfg.temperature,
            )
            self.ai.save_config(new_cfg)
            self.page.pop_dialog()
            note = "已启用" if new_cfg.configured else "已保存，但尚未启用或未填写 Key"
            self.notify(f"AI 配置{note}。", "success" if new_cfg.configured else "warning")

        def test() -> None:
            async def run_test() -> None:
                try:
                    text = await self.ai.chat(
                        [{"role": "user", "content": "只回复：AI OK"}],
                        max_tokens=1200,
                    )
                    self.notify("AI 连接成功：" + text[:40], "success")
                except Exception as exc:
                    self.notify(f"AI 连接失败：{exc}", "error")

            self.page.run_task(run_test)

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Row(
                [
                    icon_box(ft.Icons.INFO_OUTLINE_ROUNDED, color=INDIGO, bg=INDIGO_LIGHT, size=38, icon_size=18, radius=12),
                    ft.Text("AI 设置", size=19, weight=ft.FontWeight.W_700, color=INK),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self._dialog_width(520),
                content=ft.Column(
                    [
                        body(
                            "划词翻译、写作/翻译评分、PDF 试卷导入都使用同一个 OpenAI-compatible 接口。"
                            "API Key 仅保存在本机。",
                            size=11.5,
                        ),
                        base,
                        model_area,
                        api_key,
                        ft.Row([enabled, ft.Container(expand=True)], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ],
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                ),
            ),
            actions=[
                action_button("在线获取模型列表", variant="secondary", height=38, font_size=11.5, on_click=fetch_models),
                action_button("测试连接", variant="secondary", height=38, font_size=11.5, on_click=test),
                action_button("保存", height=38, font_size=11.5, on_click=save),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def translate_selection(self, text: str, *, context: str = "", source: str = "") -> None:
        """v1.4.0：划词翻译——仅依靠外部配置 AI，结果展示在鼠标附近的小浮窗。

        * 立即弹出小窗（贴指针位置），AI 返回后原地填入结果；
        * AI 未配置 → 小窗给出提示与「AI 设置」入口（不再弹全屏设置页）；
        * 再次划词自动替换内容；点 × 或 60 秒无操作自动关闭。
        """
        text = (text or "").strip()
        if not text or len(text) > 500:
            return
        self._hide_word_popup()  # v1.4.1：划新词前先自动关掉旧框
        self._selection_seq += 1
        seq = self._selection_seq
        card = self._word_popup_loading(text)
        self._show_word_popup_at_cursor(card)
        self.page.run_task(self._translate_selection_task, text, context, source, seq)

    def _word_popup_close_button(self) -> ft.Container:
        return ft.Container(
            content=ft.Icon(ft.Icons.CLOSE_ROUNDED, size=15, color=MUTED),
            width=26,
            height=26,
            border_radius=8,
            on_click=lambda _e: self._hide_word_popup(),
            ink=True,
        )

    def _word_popup_shell(self, body_controls: list[ft.Control], *, width: float = 336) -> ft.Container:
        """小窗外壳：玻璃卡片 + 标题栏（TRANSLATE 图标 + 关闭 ×）。

        v1.4.1：内容过长时限高 436px 并启用内部滚动，防止译文溢出屏幕。
        """
        long_content = self._popup_text_len(body_controls) > 240
        return ft.Container(
            width=width,
            padding=ft.Padding.all(16),
            bgcolor=DIALOG_BG,
            border=ft.Border.all(1, LINE),
            border_radius=16,
            shadow=ft.BoxShadow(
                blur_radius=36,
                color=ft.Colors.with_opacity(0.30, "#1B2A44"),
                offset=ft.Offset(0, 10),
            ),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(ft.Icons.TRANSLATE_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=30, icon_size=14, radius=9),
                            ft.Text("划词翻译", size=12, weight=ft.FontWeight.W_700, color=MUTED),
                            ft.Container(expand=True),
                            self._word_popup_close_button(),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    *body_controls,
                ],
                spacing=10,
                tight=True,
                scroll=ft.ScrollMode.AUTO if long_content else None,
                height=436 if long_content else None,
            ),
        )

    @staticmethod
    def _popup_text_len(controls: list[ft.Control] | None, _depth: int = 0) -> int:
        """估算弹窗内容文本总量（供限高启发式；深度截断防循环引用）。"""
        total = 0
        for c in controls or []:
            value = getattr(c, "value", None)
            if isinstance(value, str):
                total += len(value)
            if _depth < 6:
                child = getattr(c, "content", None)
                if child is not None:
                    total += CETApp._popup_text_len([child], _depth + 1)
                for attr in ("controls", "children"):
                    items = getattr(c, attr, None)
                    if isinstance(items, list):
                        total += CETApp._popup_text_len(items, _depth + 1)
        return total

    def _word_popup_loading(self, text: str) -> ft.Container:
        return self._word_popup_shell(
            [
                ft.Container(
                    content=ft.Text(
                        text[:120] + ("…" if len(text) > 120 else ""),
                        size=13,
                        color=INK_SOFT,
                        max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        selectable=True,
                    ),
                    width=296,
                ),
                ft.Row(
                    [
                        ft.ProgressRing(width=16, height=16, stroke_width=2.2, color=TEAL),
                        ft.Text("外部 AI 正在翻译…", size=11.5, color=FAINT),
                    ],
                    spacing=8,
                ),
            ]
        )

    def _word_popup_not_configured(self) -> ft.Container:
        def open_settings(_e=None) -> None:
            self._hide_word_popup()
            self.show_ai_settings()

        return self._word_popup_shell(
            [
                ft.Text(
                    "尚未配置外部 AI：划词翻译仅依靠已配置的 OpenAI 兼容接口，不经过 TeleAgent。",
                    size=12,
                    color=INK_SOFT,
                    style=ft.TextStyle(height=1.6),
                ),
                action_button(
                    "去配置 AI",
                    icon=ft.Icons.SETTINGS_ROUNDED,
                    height=34,
                    font_size=11.5,
                    on_click=open_settings,
                ),
            ]
        )

    async def _translate_selection_task(self, text: str, context: str, source: str, seq: int) -> None:
        await asyncio.sleep(0.65)
        if seq != self._selection_seq:
            return
        if not self.ai.available:
            if seq == self._selection_seq:
                self._show_word_popup_at_cursor(self._word_popup_not_configured())
            return
        try:
            data = await self.ai.translate_selection(text, context=context)
        except Exception as exc:
            if seq == self._selection_seq:
                self._show_word_popup_at_cursor(
                    self._word_popup_shell(
                        [
                            ft.Text(
                                f"翻译失败：{str(exc)[:180]}",
                                size=11.5,
                                color=DANGER,
                                style=ft.TextStyle(height=1.55),
                            )
                        ]
                    )
                )
            return
        if seq != self._selection_seq:
            return
        translation = str(data.get("translation") or "").strip() or "（AI 未返回译文）"
        term = str(data.get("term") or text).strip()
        phonetic = str(data.get("phonetic") or "").strip()
        pos = str(data.get("part_of_speech") or "").strip()
        example = str(data.get("example") or "").strip()

        def add_word() -> None:
            self.store.add_word(
                term,
                translation,
                context=context,
                source=source or "划词翻译",
                phonetic=phonetic,
                part_of_speech=pos,
                example=example,
            )
            self._hide_word_popup()
            self.notify(f"已加入单词本：{term}", "success")

        body: list[ft.Control] = [
            ft.Column(
                [
                    ft.Text(
                        term if term.lower() != text.strip().lower() or " " not in text.strip() else text.strip()[:40],
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=INK,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    *(
                        [ft.Text(" ".join(x for x in [pos, phonetic] if x), size=10.5, color=FAINT)]
                        if (pos or phonetic)
                        else []
                    ),
                ],
                spacing=1,
            ),
            ft.Container(
                content=ft.Text(
                    translation,
                    size=13,
                    color=INK,
                    selectable=True,
                    style=ft.TextStyle(height=1.6),
                ),
                padding=ft.Padding.all(10),
                border_radius=12,
                bgcolor=ft.Colors.with_opacity(0.5, TEAL_LIGHT),
                width=296,
            ),
        ]
        if example:
            body.append(
                ft.Text(
                    example[:160],
                    size=10.5,
                    color=INK_SOFT,
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    selectable=True,
                )
            )
        body.append(
            ft.Row(
                [
                    ft.Text("由外部 AI 生成", size=10.5, color=FAINT, expand=True),
                    action_button(
                        "加入单词本",
                        icon=ft.Icons.BOOKMARK_ADD_ROUNDED,
                        height=32,
                        font_size=11,
                        on_click=add_word,
                    ),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        self._show_word_popup_at_cursor(self._word_popup_shell(body))

        async def _auto_close() -> None:
            await asyncio.sleep(60)
            if seq == self._selection_seq:
                self._hide_word_popup()

        self.page.run_task(_auto_close)

    # --------------------------------------------------------------- shutdown
    def _on_close(self, _e=None) -> None:
        try:
            if self.current_view is not None and hasattr(self.current_view, "on_app_close"):
                self.current_view.on_app_close()
            self.store.save()
        except Exception:
            traceback.print_exc()

    def _on_error(self, e=None) -> None:
        error_log = self.store.path.parent / "ui_error.log"
        with open(error_log, "a", encoding="utf-8") as fh:
            fh.write("---- on_error ----\n")
            fh.write(repr(e) + "\n")
            fh.write(str(getattr(e, "data", "")) + "\n")
            fh.write(str(getattr(e, "error", "")) + "\n")
            fh.write(traceback.format_exc() + "\n")
        traceback.print_exc()

    def _fatal_view(self) -> None:
        control = glass_card(
            ft.Column(
                [
                    heading("页面加载失败", 24),
                    body("应用遇到错误，但本地数据不会丢失。请返回首页重试。", 13),
                    action_button("返回首页", on_click=lambda: self.navigate("home")),
                ],
                spacing=14,
            ),
            padding=28,
        )
        self.current_view = None
        self.root.controls = [
            theme_sys.background(),
            ft.SafeArea(
                content=ft.Container(content=control, padding=40, expand=True),
                expand=True,
            ),
        ]
        self.page.update()


def main(page: ft.Page) -> None:
    CETApp(page)
