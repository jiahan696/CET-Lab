"""views/reports.py — 报告页（v1.3.0）。

把「学习报告 / 历史成绩」两个功能栏合并为一个带 iOS 分段控制的页面：
* ``notes`` / ``history`` 两个旧路由照常可用，分别落到对应分段。
* 两个子视图类原封不动复用，本视图只负责分段切换与生命周期转发。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import flet as ft

from ..theme import TEAL, seg_control

if TYPE_CHECKING:
    from ..app import CETApp


class ReportsView:
    full_screen = False

    TABS = (
        ("notes", "学习报告", ft.Icons.ARTICLE_ROUNDED, "报"),
        ("history", "历史成绩", ft.Icons.INSIGHTS_ROUNDED, "绩"),
    )

    def __init__(self, app: "CETApp", *, initial: str = "notes") -> None:
        self.app = app
        self.route_key = initial if initial in {k for k, *_ in self.TABS} else "notes"
        self.sub: Any = self._build_sub(self.route_key)
        self._switching = False

    # ------------------------------------------------------------------ sub
    def _build_sub(self, route_key: str) -> Any:
        if route_key == "history":
            from .history import HistoryView

            return HistoryView(self.app)
        from .notes import NotesView

        return NotesView(self.app)

    def _select(self, route_key: str) -> None:
        if route_key == self.route_key or self._switching:
            return
        self._switching = True
        try:
            hook = getattr(self.sub, "on_leave", None)
            if hook:
                try:
                    hook()
                except Exception:
                    pass
            self.route_key = route_key
            self.sub = self._build_sub(route_key)
            self.app.render()
        finally:
            self._switching = False

    # ------------------------------------------------------------ lifecycle
    def on_leave(self) -> None:
        hook = getattr(self.sub, "on_leave", None)
        if hook:
            try:
                hook()
            except Exception:
                pass

    def on_window_resize(self, width: float) -> None:
        hook = getattr(self.sub, "on_window_resize", None)
        if hook:
            try:
                hook(width)
            except Exception:
                pass

    # --------------------------------------------------------------- build
    def build(self) -> ft.Control:
        icon, glyph = next(
            ((icon, glyph) for key, _, icon, glyph in self.TABS if key == self.route_key),
            (ft.Icons.ARTICLE_ROUNDED, "报"),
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
                    [badge, ft.Text("报告", size=15, weight=ft.FontWeight.W_700), segment],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self.sub.build(),
            ],
            spacing=12,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
