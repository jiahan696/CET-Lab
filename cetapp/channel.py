"""channel.py — 处理通道选择框（TeleAgent 桥 vs 外部配置 AI）。

导入试题 / 试卷解析 / 错题归纳 / 主观题评分四类调用统一先弹此选择框：
  * 选择 TeleAgent：沿用 skill_bridge 原有桥方式（落 pending 任务 + 唤醒
    TeleAgent 客户端，触发语预填剪贴板），本模块只负责弹框收选择。
  * 选择外部配置 AI：走 exe 内置的 OpenAI-compatible 链路；AI 未配置时
    该选项置灰不可点（按钮灰显 + 「未配置」徽标），提示先去 AI 设置。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

import flet as ft

from .theme import (
    FAINT,
    INDIGO,
    INDIGO_LIGHT,
    INK,
    INK_SOFT,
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
    divider,
    icon_box,
    pill,
    DIALOG_BG,
)

if TYPE_CHECKING:
    from .app import CETApp


def _option_card(
    *,
    icon: ft.IconData,
    title: str,
    caption: str,
    badge_text: str | None = None,
    badge_bg: str = SUCCESS_BG,
    badge_fg: str = SUCCESS,
    color: str,
    tint: str,
    enabled: bool = True,
    on_click: Callable[[], None] | None = None,
) -> ft.Container:
    header = ft.Row(
        [
            icon_box(icon, color=color, bg=tint, size=38, icon_size=18, radius=12),
            ft.Text(title, size=14.5, weight=ft.FontWeight.W_700, color=INK if enabled else MUTED),
            ft.Container(expand=True),
            *([pill(badge_text, bg=badge_bg, fg=badge_fg, size=10.5)] if badge_text else []),
        ],
        spacing=9,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    return ft.Container(
        content=ft.Column(
            [
                header,
                ft.Text(
                    caption,
                    size=11.5,
                    color=INK_SOFT if enabled else FAINT,
                    style=ft.TextStyle(height=1.55),
                ),
            ],
            spacing=7,
        ),
        padding=14,
        border_radius=14,
        bgcolor=ft.Colors.with_opacity(0.60, DIALOG_BG),
        border=ft.Border.all(1.3 if enabled else 1, color if enabled else FAINT),
        ink=enabled and on_click is not None,
        on_click=(lambda _e: on_click()) if (enabled and on_click) else None,
        opacity=1.0 if enabled else 0.72,
    )


def choose_channel(
    app: "CETApp",
    *,
    title: str,
    description: str,
    tele_caption: str,
    ai_caption: str,
    on_teleagent: Callable[[], None],
    on_ai: Callable[[], None],
) -> None:
    """v1.4.0：AI 处理统一入口选择框。

    * TeleAgent 选项始终可用（原桥方式：落任务 → 唤醒客户端 → 剪贴板预填触发语）。
    * 外部配置 AI 选项在 ``app.ai.available`` 为假时置灰，提示先去「AI 设置」。
    """
    ai_ok = bool(app.ai.available)

    def close() -> None:
        try:
            app.page.pop_dialog()
        except Exception:
            pass

    def pick_teleagent() -> None:
        close()
        on_teleagent()

    def pick_ai() -> None:
        close()
        on_ai()

    def open_ai_settings() -> None:
        close()
        app.show_ai_settings()

    ai_card = _option_card(
        icon=ft.Icons.AUTO_AWESOME_ROUNDED,
        title="外部配置 AI 处理",
        caption=ai_caption if ai_ok else (ai_caption + "（当前未配置 API，先到「AI 设置」填写并启用后可用）"),
        badge_text="未配置" if not ai_ok else "已就绪",
        badge_bg=WARNING_BG if not ai_ok else SUCCESS_BG,
        badge_fg=WARNING if not ai_ok else SUCCESS,
        color=TEAL,
        tint=TEAL_LIGHT,
        enabled=ai_ok,
        on_click=pick_ai if ai_ok else None,
    )
    dialog = ft.AlertDialog(
        modal=True,
        bgcolor=DIALOG_BG,
        shape=ft.RoundedRectangleBorder(radius=24),
        title=ft.Row(
            [
                icon_box(ft.Icons.ALT_ROUTE_ROUNDED, color=INDIGO, bg=INDIGO_LIGHT, size=36, icon_size=17, radius=11),
                ft.Text(title, size=17, weight=ft.FontWeight.W_700, color=INK),
            ],
            spacing=10,
        ),
        content=ft.Container(
            width=app._dialog_width(500),
            content=ft.Column(
                [
                    ft.Text(description, size=11.5, color=INK_SOFT, style=ft.TextStyle(height=1.55)),
                    _option_card(
                        icon=ft.Icons.SMART_TOY_ROUNDED,
                        title="TeleAgent 处理（推荐）",
                        caption=tele_caption,
                        badge_text="随时可用",
                        color=INDIGO,
                        tint=INDIGO_LIGHT,
                        enabled=True,
                        on_click=pick_teleagent,
                    ),
                    ai_card,
                    *(
                        [
                            ft.Row(
                                [
                                    ft.Text("", expand=True),
                                    action_button(
                                        "去配置 AI",
                                        icon=ft.Icons.SETTINGS_ROUNDED,
                                        variant="secondary",
                                        height=34,
                                        font_size=11.5,
                                        on_click=open_ai_settings,
                                    ),
                                ]
                            )
                        ]
                        if not ai_ok
                        else []
                    ),
                ],
                spacing=11,
                tight=True,
            ),
        ),
        actions=[
            ft.TextButton("取消", on_click=lambda _e: close()),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    app.page.show_dialog(dialog)
