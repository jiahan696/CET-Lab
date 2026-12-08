"""views/study.py — 学习页（v1.3.0；v1.4.0 增「查词」分段）。

把「刷题 / 单词 / 查词 / 错题」四个功能栏合并为一个带 iOS 分段控制的页面：
* ``practice`` / ``wordbook`` / ``wrongbook`` 三个旧路由全部照常可用，
  分别落到对应分段（外部 navigate("practice", category=...) 不受影响）；
  新 ``dictionary`` 路由为 v1.4.0 新增。
* 子视图类原封不动复用（build/notify/桥接逻辑零改动），本视图只负责
  分段切换与生命周期钩子转发。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import flet as ft

from ..theme import TEAL, seg_control

if TYPE_CHECKING:
    from ..app import CETApp


class StudyView:
    full_screen = False

    TABS = (
        ("practice", "刷题", ft.Icons.EDIT_NOTE_ROUNDED, "学"),
        ("wordbook", "单词", ft.Icons.MENU_BOOK_ROUNDED, "词"),
        ("dictionary", "查词", ft.Icons.SEARCH_ROUNDED, "查"),
        ("wrongbook", "错题", ft.Icons.BOOKMARK_ROUNDED, "错"),
    )

    def __init__(self, app: "CETApp", *, initial: str = "practice", category: str | None = None) -> None:
        self.app = app
        self.route_key = initial if initial in {k for k, *_ in self.TABS} else "practice"
        self._category = category
        self.sub: Any = self._build_sub(self.route_key, category)
        self._switching = False

    # ------------------------------------------------------------------ sub
    def _build_sub(self, route_key: str, category: str | None) -> Any:
        if route_key == "wordbook":
            from .wordbook import WordbookView

            return WordbookView(self.app)
        if route_key == "dictionary":
            from .dictionary import DictionaryView

            return DictionaryView(self.app)
        if route_key == "wrongbook":
            from .wrongbook import WrongbookView

            return WrongbookView(self.app)
        from .practice import PracticeView

        return PracticeView(self.app, category=category)

    def _select(self, route_key: str) -> None:
        if route_key == self.route_key or self._switching:
            return
        self._switching = True
        try:
            self._forward_leave()
            self.route_key = route_key
            self._category = None
            self.sub = self._build_sub(route_key, None)
            self.app.render()
        finally:
            self._switching = False

    # ------------------------------------------------------------ lifecycle
    def _forward_leave(self) -> None:
        hook = getattr(self.sub, "on_leave", None)
        if hook:
            try:
                hook()
            except Exception:
                pass

    def on_leave(self) -> None:
        self._forward_leave()

    def on_window_resize(self, width: float) -> None:
        hook = getattr(self.sub, "on_window_resize", None)
        if hook:
            try:
                hook(width)
            except Exception:
                pass

    def on_app_close(self) -> None:
        hook = getattr(self.sub, "on_app_close", None)
        if hook:
            try:
                hook()
            except Exception:
                pass

    # --------------------------------------------------------------- build
    def build(self) -> ft.Control:
        icon, glyph = next(
            ((icon, glyph) for key, _, icon, glyph in self.TABS if key == self.route_key),
            (ft.Icons.EDIT_NOTE_ROUNDED, "学"),
        )
        badge = ft.Container(
            width=30,
            height=30,
            border_radius=9,
            bgcolor=ft.Colors.with_opacity(0.14, TEAL),
            alignment=ft.Alignment(0, 0),
            content=ft.Text(glyph, size=13, weight=ft.FontWeight.W_700, color=TEAL),
        )
        segment = seg_control(
            [(key, label) for key, label, _, _ in self.TABS],
            self.route_key,
            self._select,
        )
        return ft.Column(
            [
                ft.Row(
                    [badge, ft.Text("学习", size=15, weight=ft.FontWeight.W_700), segment],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self.sub.build(),
            ],
            spacing=12,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
