"""views/settings.py — 设置页（v1.3.0）。iOS 设置风格：分组卡片 + 行式布局。

全部交互控件复用本应用已验证可靠渲染的纯 Container/Text 组件链
（seg_control 分段器 / 色点 / action_button），不使用平台视图类控件。
"""
from __future__ import annotations

import colorsys
import os
import shutil
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any

import flet as ft

from .. import APP_VERSION
from ..recycle import (
    KIND_LABELS,
    empty as bin_empty,
    items as bin_items,
    purge as bin_purge,
    restore as bin_restore,
    restore_note_file,
)
from ..theme import (
    ACCENT_SWATCH,
    APPEARANCE_OPTIONS,
    BG_BLUR_OPTIONS,
    BG_DIM_OPTIONS,
    BG_FIT_OPTIONS,
    DANGER,
    FAINT,
    FONT_OPTIONS,
    GLASS_DEFAULTS,
    INK,
    INK_SOFT,
    MUTED,
    RENDER_MODE_OPTIONS,
    SCALE_OPTIONS,
    SKY,
    SOLID_PRESETS,
    SOLID_PRESET_OPTIONS,
    TEAL,
    action_button,
    body,
    divider,
    eyebrow,
    glass_card,
    heading,
    icon_box,
    is_hex_accent,
    seg_control,
    text_action,
)

if TYPE_CHECKING:
    from ..app import CETApp


def _hsv_hex(hue: float, saturation: float, value: float) -> str:
    r, g, b = colorsys.hsv_to_rgb(hue % 360.0 / 360.0, max(0.0, min(1.0, saturation)), max(0.0, min(1.0, value)))
    return f"#{round(r * 255):02X}{round(g * 255):02X}{round(b * 255):02X}"


def _hex_hsv(color: str) -> tuple[float, float, float]:
    raw = color if isinstance(color, str) and is_hex_accent(color) else "#0A7AFF"
    raw = raw.lstrip("#")
    r, g, b = (int(raw[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return h * 360.0, s, v


def _row(title: str, subtitle: str, control: ft.Control) -> ft.Container:
    """Compact iOS settings row: label on the left, control on the right.

    On narrow windows the two columns stack; on desktop the control keeps its
    natural width instead of stretching across a nearly empty full-width card.
    """
    return ft.Container(
        content=ft.ResponsiveRow(
            [
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(title, size=13, weight=ft.FontWeight.W_600, color=INK),
                            body(subtitle, size=11.5, color=FAINT),
                        ],
                        spacing=1,
                        tight=True,
                    ),
                    col={"xs": 12, "md": 7},
                ),
                ft.Container(
                    content=control,
                    alignment=ft.Alignment(1, 0),
                    col={"xs": 12, "md": 5},
                ),
            ],
            spacing=14,
            run_spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=ft.Padding.symmetric(horizontal=16, vertical=8),
    )


def _group(title: str, icon: ft.IconData, rows: list[ft.Control]) -> ft.Control:
    separated: list[ft.Control] = []
    for index, row in enumerate(rows):
        if index:
            separated.append(ft.Container(margin=ft.Margin.only(left=16), content=divider()))
        separated.append(row)
    return glass_card(
        ft.Column(
            [
                ft.Text(title, size=14.5, weight=ft.FontWeight.W_700, color=INK),
                *separated,
            ],
            spacing=4,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        ),
        padding=16,
        radius=16,
        fill=1.0,
    )


class SettingsView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.store = app.store

    # ---------------------------------------------------------------- build
    def build(self) -> ft.Control:
        settings = self.store.settings()
        return ft.Column(
            [
                self._header(),
                self._appearance_group(settings),
                self._background_group(settings),
                self._function_group(settings),
                self._recycle_group(),
                self._about_group(),
            ],
            spacing=14,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )

    def _header(self) -> ft.Control:
        return ft.Column(
            [
                eyebrow("SETTINGS · 设置"),
                heading("设置", size=27),
                body("外观、回收站与数据管理。所有偏好保存在本地。", size=12.5),
            ],
            spacing=2,
        )

    # ------------------------------------------------------------ appearance
    def _appearance_group(self, settings: dict) -> ft.Control:
        """Desk-tool 主题体系：渲染模式（玻璃/纯色）× 主题模式 × 自定义参数。"""
        render_seg = seg_control(
            list(RENDER_MODE_OPTIONS),
            settings.get("render_mode", "glass"),
            lambda key: self._set("render_mode", key),
        )
        rows: list[ft.Control] = [
            _row("渲染模式", "玻璃拟态或纯色面板（Desk-tool 同款）。", render_seg),
        ]
        if settings.get("render_mode", "glass") == "glass":
            rows.extend(self._glass_rows(settings))
        else:
            rows.extend(self._solid_rows(settings))
        font_seg = seg_control(
            [(key or "default", label) for key, label in FONT_OPTIONS],
            settings["font_family"] or "default",
            lambda key: self._set("font_family", "" if key == "default" else key),
        )
        scale_seg = seg_control(
            [(str(value), label) for value, label in SCALE_OPTIONS],
            str(float(settings["font_scale"])),
            lambda key: self._set("font_scale", float(key)),
        )
        rows.append(_row("字体", "正文使用的字体族（中英文）。", font_seg))
        rows.append(_row("字号", "全局文字大小，复习更多内容可选「紧凑」。", scale_seg))
        return _group("外观", ft.Icons.PALETTE_ROUNDED, rows)

    # ------------------------------------------------------------ glass rows
    def _slider_row(
        self,
        title: str,
        subtitle: str,
        key: str,
        settings: dict,
        mn: float,
        mx: float,
        divisions: int,
        *,
        force_custom: bool = False,
    ) -> ft.Control:
        value = float(settings.get(key) if settings.get(key) is not None else GLASS_DEFAULTS.get(key, mn))
        value = max(mn, min(mx, value))

        def commit(event) -> None:
            if force_custom:
                self.store.settings_set("appearance", "custom")
            self.store.settings_set(key, float(event.control.value))
            self.app.apply_appearance()
            self._rerender()

        slider = ft.Slider(
            min=mn,
            max=mx,
            divisions=divisions,
            value=value,
            label="{value}",
            round=0,
            active_color=TEAL,
            thumb_color=TEAL,
            expand=True,
            on_change_end=commit,
        )
        hint = ft.Text(f"{value:.0f}", size=11.5, color=FAINT, no_wrap=True)
        return _row(
            title,
            subtitle,
            ft.Column([ft.Row([slider, hint], spacing=10)], spacing=0),
        )

    def _glass_rows(self, settings: dict) -> list[ft.Control]:
        appearance_seg = seg_control(
            [(key, label) for key, label in APPEARANCE_OPTIONS],
            settings["appearance"],
            lambda key: self._set("appearance", key),
        )
        rows = [
            _row("主题模式", "跟随系统 / 浅色 / 深色 / 自定义玻璃。", appearance_seg),
            _row("强调色", "按钮、标签与进度条的主色。", self._color_field("accent", settings["accent"])),
            _row(
                "玻璃参数",
                "拖动任一滑杆会自动进入自定义玻璃。",
                action_button(
                    "恢复默认值",
                    variant="ghost",
                    height=34,
                    font_size=11.5,
                    on_click=lambda: self._reset_glass(),
                ),
            ),
            self._slider_row("玻璃透明度", "数值越低卡片越通透。", "glass_opacity", settings, 0, 100, 20, force_custom=True),
            self._slider_row("背景模糊", "作用于背景图与默认玻璃壁纸。", "glass_blur", settings, 0, 60, 12, force_custom=True),
            self._slider_row("卡片圆角", "玻璃卡片的圆角半径。", "glass_radius", settings, 12, 60, 12, force_custom=True),
            self._slider_row("文字对比", "越高文字越亮越清晰。", "glass_contrast", settings, 30, 100, 14, force_custom=True),
            self._slider_row("边框宽度", "0-4 像素玻璃描边。", "glass_border_width", settings, 0, 4, 4, force_custom=True),
            self._slider_row("边框亮度", "白色描边的不透明度。", "glass_border_opacity", settings, 0, 100, 20, force_custom=True),
        ]
        return rows

    def _reset_glass(self) -> None:
        for key, value in GLASS_DEFAULTS.items():
            self.store.settings_set(key, value)
        self.app.apply_appearance()
        self._rerender()

    # ------------------------------------------------------------ solid rows
    def _solid_rows(self, settings: dict) -> list[ft.Control]:
        def pick_preset(key: str) -> None:
            if key in SOLID_PRESETS:
                for k, v in SOLID_PRESETS[key].items():
                    self.store.settings_set(k, v)
                self.store.settings_set("solid_preset", key)
            else:
                self.store.settings_set("solid_preset", "custom")
            self.app.apply_appearance()
            self._rerender()

        preset_seg = seg_control(list(SOLID_PRESET_OPTIONS), settings.get("solid_preset", "black"), pick_preset)
        rows = [_row("纯色预设", "黑 / 白 快速预设，或完全自定义。", preset_seg)]
        rows.append(_row("背景色", "纯色面板的底色。", self._color_field("solid_bg", settings.get("solid_bg", "#000000"))))
        rows.append(self._slider_row("背景不透明度", "面板底色的透明度。", "solid_bg_opacity", settings, 0, 100, 20))
        rows.append(_row("文字色", "面板上文字的主色。", self._color_field("solid_text", settings.get("solid_text", "#FFFFFF"))))
        rows.append(self._slider_row("文字不透明度", "文字整体浓淡。", "solid_text_opacity", settings, 0, 100, 20))
        rows.append(self._slider_row("文字对比度", "低对比时文字向背景色靠。", "solid_text_contrast", settings, 30, 100, 14))
        return rows

    # ------------------------------------------------------------- colorfield
    def _color_field(self, key: str, current: str) -> ft.Control:
        """Free HSV palette + a few quick swatches. No HEX text input."""
        if key == "accent":
            palette_colors = list(ACCENT_SWATCH.values())
            seed = current if is_hex_accent(current) else ACCENT_SWATCH.get(str(current), "#0A7AFF")
        elif key == "solid_text":
            palette_colors = ["#D7D7DE", "#C7C9D1", "#9AA0AA", "#38352F", "#292824", "#FFFFFF"]
            seed = current if is_hex_accent(current) else "#38352F"
        else:
            palette_colors = ["#17181C", "#20242E", "#2D3442", "#E9E5DC", "#F4F1EA", "#FFFFFF"]
            seed = current if is_hex_accent(current) else "#E9E5DC"
        if not is_hex_accent(seed):
            seed = "#0A7AFF"
        hue, saturation, value = _hex_hsv(seed)

        area_width, area_height = 224, 132
        base = ft.Container(width=area_width, height=area_height, bgcolor=_hsv_hex(hue, 1, 1), border_radius=12)
        white = ft.Container(
            width=area_width,
            height=area_height,
            border_radius=12,
            gradient=ft.LinearGradient(
                begin=ft.Alignment(-1, 0),
                end=ft.Alignment(1, 0),
                colors=["#FFFFFF", "#00FFFFFF"],
            ),
        )
        black = ft.Container(
            width=area_width,
            height=area_height,
            border_radius=12,
            gradient=ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=["#00000000", "#000000"],
            ),
        )
        marker = ft.Container(
            width=16,
            height=16,
            border_radius=8,
            left=max(0, min(area_width - 16, saturation * (area_width - 16))),
            top=max(0, min(area_height - 16, (1.0 - value) * (area_height - 16))),
            bgcolor=_hsv_hex(hue, saturation, value),
            border=ft.Border.all(2, "#FFFFFF"),
        )
        preview = ft.Container(width=42, height=42, border_radius=21, bgcolor=_hsv_hex(hue, saturation, value), border=ft.Border.all(1, MUTED))
        area_marker = ft.Stack([base, white, black, marker], width=area_width, height=area_height)

        hue_marker = ft.Container(
            width=3,
            height=18,
            left=max(0, min(area_width - 3, hue / 360.0 * (area_width - 3))),
            top=0,
            bgcolor="#FFFFFF",
            border=ft.Border.all(1, "#00000066"),
        )
        hue_strip = ft.Stack(
            [
                ft.Container(
                    width=area_width,
                    height=16,
                    border_radius=8,
                    gradient=ft.LinearGradient(
                        begin=ft.Alignment(-1, 0),
                        end=ft.Alignment(1, 0),
                        colors=["#FF0000", "#FFFF00", "#00FF00", "#00FFFF", "#0000FF", "#FF00FF", "#FF0000"],
                    ),
                ),
                hue_marker,
            ],
            width=area_width,
            height=18,
        )

        def render_selection() -> str:
            color = _hsv_hex(hue, saturation, value)
            base.bgcolor = _hsv_hex(hue, 1, 1)
            marker.bgcolor = color
            marker.left = max(0, min(area_width - 16, saturation * (area_width - 16)))
            marker.top = max(0, min(area_height - 16, (1.0 - value) * (area_height - 16)))
            preview.bgcolor = color
            hue_marker.left = max(0, min(area_width - 3, hue / 360.0 * (area_width - 3)))
            self.app.page.update()
            return color

        def update_area(event) -> None:
            nonlocal saturation, value
            point = getattr(event, "local_position", None)
            if point is None:
                return
            saturation = max(0.0, min(1.0, float(point.x) / area_width))
            value = 1.0 - max(0.0, min(1.0, float(point.y) / area_height))
            render_selection()

        def update_hue(event) -> None:
            nonlocal hue
            point = getattr(event, "local_position", None)
            if point is None:
                return
            hue = max(0.0, min(359.9, float(point.x) / area_width * 360.0))
            render_selection()

        def commit(_event=None) -> None:
            self._set_color(key, _hsv_hex(hue, saturation, value))

        area_gesture = ft.GestureDetector(
            content=area_marker,
            on_tap_down=update_area,
            on_tap_up=commit,
            on_pan_update=update_area,
            on_pan_end=commit,
        )
        hue_gesture = ft.GestureDetector(
            content=hue_strip,
            on_tap_down=update_hue,
            on_tap_up=commit,
            on_pan_update=update_hue,
            on_pan_end=commit,
        )
        quick = ft.Row(
            [
                ft.Container(
                    width=24,
                    height=24,
                    border_radius=12,
                    bgcolor=color,
                    border=ft.Border.all(2.5, TEAL) if color.upper() == seed.upper() else ft.Border.all(1, MUTED),
                    tooltip=color,
                    on_click=lambda _e, c=color: self._set_color(key, c),
                )
                for color in palette_colors
            ],
            spacing=7,
            tight=True,
            wrap=True,
        )
        return ft.Column(
            [
                quick,
                ft.Row([area_gesture, ft.Container(content=preview, padding=ft.Padding.only(left=10))], spacing=4, tight=True),
                hue_gesture,
            ],
            spacing=8,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.END,
        )

    def _accent_dots(self, active: str) -> ft.Control:
        dots: list[ft.Control] = []
        for key, color in ACCENT_SWATCH.items():
            is_active = key == active
            dots.append(
                ft.Container(
                    width=24,
                    height=24,
                    border_radius=12,
                    bgcolor=color,
                    border=ft.Border.all(2.5, TEAL) if is_active else None,
                    on_click=lambda _e, k=key: self._set("accent", k),
                    tooltip=key,
                )
            )
        return ft.Row(dots, spacing=8, tight=True)

    # -------------------------------------------------------------- background
    def _background_group(self, settings: dict) -> ft.Control:
        has_image = bool(settings.get("bg_image"))
        pick_row = _row(
            "背景图片",
            "选一张本机图片铺满全应用背景，会自动复制到数据目录。",
            action_button(
                "更换图片" if has_image else "选择图片",
                icon=ft.Icons.IMAGE_ROUNDED,
                variant="secondary",
                height=34,
                font_size=11.5,
                on_click=lambda: self.app.page.run_task(self._pick_bg_image),
            ),
        )
        rows = [pick_row]
        if has_image:
            fit_seg = seg_control(
                list(BG_FIT_OPTIONS),
                settings.get("bg_image_fit", "cover"),
                lambda key: self._set("bg_image_fit", key),
            )
            blur_seg = seg_control(
                [(str(value), label) for value, label in BG_BLUR_OPTIONS],
                str(int(settings.get("bg_image_blur", 0) or 0)),
                lambda key: self._set("bg_image_blur", int(key)),
            )
            dim_seg = seg_control(
                [(str(value), label) for value, label in BG_DIM_OPTIONS],
                str(float(settings.get("bg_image_dim", 1.0) or 1.0)),
                lambda key: self._set("bg_image_dim", float(key)),
            )
            clear_row = _row(
                "清除背景",
                "恢复默认的纯色渐变背景。",
                action_button(
                    "清除",
                    icon=ft.Icons.WALLPAPER_ROUNDED,
                    variant="ghost",
                    height=34,
                    font_size=11.5,
                    on_click=lambda: self._set("bg_image", ""),
                ),
            )
            rows.extend(
                [
                    _row("显示模式", "填充裁切 / 完整显示 / 拉伸铺满 / 原始大小。", fit_seg),
                    _row("图片模糊", "背景太抢眼时可以加一点模糊。", blur_seg),
                    _row("图片淡化", "淡化后前景卡片与文字更清晰。", dim_seg),
                    clear_row,
                ]
            )
        return _group("背景图", ft.Icons.WALLPAPER_ROUNDED, rows)

    async def _pick_bg_image(self) -> None:
        files = await self.app.file_picker.pick_files(
            dialog_title="选择背景图片",
            file_type=ft.FilePickerFileType.IMAGE,
            allow_multiple=False,
        )
        if not files:
            return
        raw = getattr(files[0], "path", "") or ""
        if not raw:
            self.app.notify("无法读取所选图片路径。", "error")
            return
        source = Path(raw)
        if not source.is_file():
            self.app.notify("所选文件不存在。", "error")
            return
        # 复制进数据目录，避免原位置被删除/移动后背景失效
        try:
            target_dir = self.store.path.parent / "backgrounds"
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / f"bg{source.suffix.lower()}"
            shutil.copy2(source, target)
            self._set("bg_image", str(target))
            self.app.notify("背景图片已应用。", "success")
        except OSError as exc:
            traceback.print_exc()
            self.app.notify(f"复制背景图片失败：{exc}", "error")

    # ------------------------------------------------------------- function
    def _function_group(self, settings: dict) -> ft.Control:
        recycle_seg = seg_control(
            [("on", "开启"), ("off", "关闭")],
            "on" if bool(settings["recycle_enabled"]) else "off",
            lambda key: self._set("recycle_enabled", key == "on"),
        )
        rows = [
            _row(
                "回收站",
                "开启后删除先进回收站，可随时恢复；关闭则直接删除（旧行为）。",
                recycle_seg,
            ),
            _row(
                "AI 设置",
                "划词翻译、写作翻译评分使用的 OpenAI 兼容接口。",
                action_button(
                    "打开",
                    icon=ft.Icons.INFO_OUTLINE_ROUNDED,
                    variant="secondary",
                    height=34,
                    font_size=11.5,
                    on_click=lambda: self.app.show_ai_settings(),
                ),
            ),
            _row(
                "数据目录",
                "试卷、成绩、模型与导出文件都保存在这里。",
                action_button(
                    "打开文件夹",
                    icon=ft.Icons.FOLDER_OPEN_ROUNDED,
                    variant="secondary",
                    height=34,
                    font_size=11.5,
                    on_click=self._open_data_dir,
                ),
            ),
        ]
        return _group("功能", ft.Icons.TUNE_ROUNDED, rows)

    # --------------------------------------------------------------- recycle
    def _recycle_group(self) -> ft.Control:
        rows = self._recycle_rows()
        header = ft.Row(
            [
                icon_box(ft.Icons.DELETE_ROUNDED, size=34, icon_size=16, radius=10),
                ft.Text("回收站", size=14.5, weight=ft.FontWeight.W_700, color=INK),
                ft.Container(expand=True),
                action_button(
                    "清空回收站",
                    variant="danger",
                    height=32,
                    font_size=11,
                    on_click=self._confirm_empty,
                ) if rows else ft.Container(),
            ],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        content: list[ft.Control] = [header]
        if not rows:
            content.append(
                ft.Container(
                    content=body("回收站是空的。被初步删除的错题、单词、试卷与报告会先到这里。", size=12),
                    padding=ft.Padding.symmetric(horizontal=16, vertical=18),
                    alignment=ft.Alignment(0, 0),
                )
            )
        else:
            content.extend(rows)
        return glass_card(
            ft.Column(content, spacing=4, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
            padding=16,
            radius=16,
            fill=1.0,
        )

    def _recycle_rows(self) -> list[ft.Control]:
        data_dir = self.store.path.parent
        rows: list[ft.Control] = []
        for index, entry in enumerate(bin_items(data_dir)):
            kind = entry.get("kind", "")
            title = str(entry.get("title", ""))[:40]
            deleted = str(entry.get("deleted_at", ""))[:16].replace("T", " ")
            rows.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Container(
                                width=30,
                                height=30,
                                border_radius=9,
                                bgcolor=SKY,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    KIND_LABELS.get(kind, "件")[:1],
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=INK_SOFT,
                                ),
                            ),
                            ft.Column(
                                [
                                    ft.Text(
                                        title or "（无标题）",
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=INK,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        expand=True,
                                    ),
                                    body(f"{KIND_LABELS.get(kind, '内容')} · 删除于 {deleted}", size=11.5, color=FAINT),
                                ],
                                spacing=1,
                                expand=True,
                            ),
                            text_action("恢复", self._make_restore(entry), icon=ft.Icons.RESTORE_ROUNDED, size=11.5),
                            text_action(
                                "彻底删除",
                                self._make_purge(entry),
                                icon=ft.Icons.DELETE_FOREVER_ROUNDED,
                                color=DANGER,
                                size=11.5,
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    padding=ft.Padding.symmetric(horizontal=16, vertical=9),
                )
            )
        return rows

    def _make_restore(self, entry: dict):
        def restore_it() -> None:
            data_dir = self.store.path.parent
            kind, item_id = entry.get("kind", ""), entry.get("id", "")
            record = bin_restore(data_dir, kind, item_id)
            if record is None:
                self.app.notify("回收站里已找不到该条目。", "warning")
                self._rerender()
                return
            payload = record.get("payload") or {}
            if kind == "wrong":
                self.store.restore_wrong(payload)
            elif kind == "word":
                self.store.restore_word(payload)
            elif kind == "paper":
                self.app.sync_trash_filter()
            elif kind == "note":
                restore_note_file(data_dir, item_id)
            self.app.notify(f"已恢复：{record.get('title', item_id)}", "success")
            self._rerender()

        return restore_it

    def _make_purge(self, entry: dict):
        def purge_it() -> None:
            data_dir = self.store.path.parent
            kind, item_id = entry.get("kind", ""), entry.get("id", "")
            record = bin_purge(data_dir, kind, item_id)
            if record is None:
                self._rerender()
                return
            if kind == "paper":
                self.app.library.delete_imported(item_id)
                self.app.sync_trash_filter()
            self.app.notify(f"已彻底删除：{record.get('title', item_id)}", "info")
            self._rerender()

        return purge_it

    def _confirm_empty(self) -> None:
        if not bin_items(self.store.path.parent):
            return
        self.app.confirm(
            "清空回收站？",
            "回收站里的所有内容将被彻底删除，且无法恢复。",
            confirm_label="彻底清空",
            danger=True,
            on_confirm=self._empty_now,
        )

    def _empty_now(self) -> None:
        data_dir = self.store.path.parent
        # 试卷需要物理删除文件；其余只清条目（note 的回收文件由 empty 删除）
        for entry in bin_items(data_dir, kind="paper"):
            paper_id = entry.get("id", "")
            if paper_id:
                self.app.library.delete_imported(paper_id)
        removed = bin_empty(data_dir)
        self.app.sync_trash_filter()
        self.app.notify(f"已清空回收站（{removed} 项被彻底删除）。", "success")
        self._rerender()

    # ----------------------------------------------------------------- about
    def _about_group(self) -> ft.Control:
        version_row = _row(
            "版本",
            "CET Glass Lab · TeleAgent 版，识别模型已内置，零联网。",
            ft.Text(f"v{APP_VERSION}", size=12.5, weight=ft.FontWeight.W_700, color=INK_SOFT),
        )
        privacy_row = _row(
            "数据与隐私",
            "全部数据保存在本机 JSON 文件中，不联网、不上传。",
            ft.Icon(ft.Icons.LOCK_ROUNDED, size=18, color=TEAL),
        )
        return _group("关于", ft.Icons.INFO_ROUNDED, [version_row, privacy_row])

    # -------------------------------------------------------------- helpers
    def _set(self, key: str, value: Any) -> None:
        self.store.settings_set(key, value)
        self.app.apply_appearance()
        self._rerender()

    def _set_color(self, key: str, value: str) -> None:
        if key in {"solid_bg", "solid_text"}:
            self.store.settings_set("solid_preset", "custom")
        self._set(key, value)

    def _rerender(self) -> None:
        self.app.rerender()

    def _open_data_dir(self) -> None:
        path = self.store.path.parent
        try:
            os.startfile(str(path))  # noqa: S606 - 用户在设置页主动打开本机数据目录
        except OSError:
            self.app.notify(f"无法打开目录：{path}", "error")
