from __future__ import annotations

import asyncio
import json
import traceback
from pathlib import Path
from typing import TYPE_CHECKING

import flet as ft

from ..pdf_import import build_imported_paper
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
    WARNING_BG,
    WHITE,
    action_button,
    body,
    divider,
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
from ..utils import now_iso

if TYPE_CHECKING:
    from ..app import CETApp


class ImportPaperView:
    full_screen = False

    def __init__(self, app: "CETApp") -> None:
        self.app = app
        self.store = app.store
        self.level = "CET-4"
        self.question_pdf: Path | None = None
        self.answer_pdf: Path | None = None
        self.audio: Path | None = None
        self.name_value = ""
        self.minutes_value = "125"
        self.use_vision_value = True
        self.busy = False

    def build(self) -> ft.Control:
        self.name_field = ft.TextField(
            label="试卷名称",
            value=self.name_value,
            hint_text="例如：我的四级模考卷",
            border_radius=12,
            filled=True,
            bgcolor=ft.Colors.with_opacity(0.46, SURFACE),
            border_color="#D8E4EE",
            focused_border_color=TEAL,
            color=INK,
            text_size=12,
            on_change=lambda e: setattr(self, "name_value", e.control.value or ""),
        )
        self.minutes_field = ft.TextField(
            label="答题时间（分钟）",
            value=self.minutes_value,
            border_radius=12,
            filled=True,
            bgcolor=ft.Colors.with_opacity(0.46, SURFACE),
            border_color="#D8E4EE",
            focused_border_color=TEAL,
            color=INK,
            text_size=12,
            keyboard_type=ft.KeyboardType.NUMBER,
            width=170,
            on_change=lambda e: setattr(self, "minutes_value", e.control.value or ""),
        )
        self.use_vision = ft.Checkbox(
            label="用 AI 视觉识别答案 PDF（扫描件适用，较慢）",
            value=self.use_vision_value,
            active_color=TEAL,
            on_change=lambda e: setattr(self, "use_vision_value", bool(e.control.value)),
        )
        self.progress_text = ft.Text("", size=11.5, color=FAINT)
        header = ft.Row(
            [
                ft.Container(
                    width=34,
                    height=34,
                    border_radius=10,
                    bgcolor=ft.Colors.with_opacity(0.55, SURFACE),
                    border=ft.Border.all(1, LINE_SOFT),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(ft.Icons.ARROW_BACK_ROUNDED, size=17, color=INK_SOFT),
                    on_click=lambda _e: self.app.navigate("exam"),
                    ink=True,
                ),
                ft.Column(
                    [
                        eyebrow("IMPORT CENTER · 试卷导入"),
                        heading("导入一套新试卷", size=25),
                        body("上传真题 PDF、答案解析 PDF 与听力音频，选择 TeleAgent 或外部 AI 解析。", size=12),
                    ],
                    spacing=0,
                    expand=True,
                ),
                pill("AI " + ("可用" if self.app.ai.available else "未配置"), icon=ft.Icons.INFO_OUTLINE_ROUNDED, bg=SUCCESS_BG if self.app.ai.available else WARNING_BG, fg=SUCCESS if self.app.ai.available else WARNING),
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        left = glass_card(
            ft.Column(
                [
                    self._upload_row(
                        "1",
                        "真题 PDF",
                        "包含题目，最好也包含答案页",
                        ft.Icons.PICTURE_AS_PDF_ROUNDED,
                        self.question_pdf,
                        lambda: self._pick_question(),
                        required=True,
                    ),
                    divider(),
                    self._upload_row(
                        "2",
                        "答案解析 PDF（可选）",
                        "答案与解析单独成册时上传；扫描件可用 AI 识别",
                        ft.Icons.FACT_CHECK_ROUNDED,
                        self.answer_pdf,
                        lambda: self._pick_answer(),
                    ),
                    divider(),
                    self._upload_row(
                        "3",
                        "听力音频（可选）",
                        "MP3 / WAV / M4A，导入后考试中播放",
                        ft.Icons.HEADPHONES_ROUNDED,
                        self.audio,
                        lambda: self._pick_audio(),
                    ),
                    divider(),
                    ft.Row(
                        [
                            ft.Text("级别", size=11, color=FAINT),
                            self._level_chip("CET-4", "四级"),
                            self._level_chip("CET-6", "六级"),
                            ft.Container(expand=True),
                            text_action("AI 设置", self.app.show_ai_settings, icon=ft.Icons.INFO_OUTLINE_ROUNDED, size=11.5),
                        ],
                        spacing=7,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self.name_field,
                    ft.Row([self.minutes_field, ft.Container(expand=True)], spacing=10),
                    self.use_vision,
                    ft.Container(
                        content=ft.Row(
                            [
                                icon_box(ft.Icons.INFO_OUTLINE_ROUNDED, color=INDIGO, bg=INDIGO_LIGHT, size=32, icon_size=15, radius=10),
                                ft.Text(
                                    "模板：cet-glass-paper/v1。导入后可在本地 JSON 中查看、修改。"
                                    "答案与题目在同一 PDF 或分离 PDF 均可。",
                                    size=11.5,
                                    color=INK_SOFT,
                                    style=ft.TextStyle(height=1.55),
                                    expand=True,
                                ),
                            ],
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.START,
                        ),
                        padding=11,
                        border_radius=12,
                        bgcolor=ft.Colors.with_opacity(0.38, SURFACE),
                    ),
                    self.progress_text,
                    action_button(
                        "开始解析并导入",
                        icon=ft.Icons.INFO_OUTLINE_ROUNDED,
                        height=46,
                        font_size=13,
                        on_click=self._start_import,
                    ),
                ],
                spacing=12,
            ),
            padding=16,
            col={"xs": 12, "lg": 8},
        )
        right = glass_card(
            ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(ft.Icons.ACCOUNT_TREE_ROUNDED, color=TEAL, bg=TEAL_LIGHT, size=38, icon_size=18, radius=12),
                            ft.Column(
                                [
                                    ft.Text("识别流程", size=16, weight=ft.FontWeight.W_700, color=INK),
                                    body("双通道：TeleAgent 桥 / 外部配置 AI", size=11.5),
                                ],
                                spacing=0,
                            ),
                        ],
                        spacing=9,
                    ),
                    divider(),
                    self._bridge_status_row(),
                    self._step("01", "选择文件", "上传真题 PDF、答案 PDF 与听力音频。"),
                    self._step("02", "选处理通道", "弹窗二选一：TeleAgent（自动唤醒+剪贴板触发语）或外部配置 AI（未配置时置灰，可先去 AI 设置）。"),
                    self._step("03", "解析生成 JSON", "TeleAgent 解析完自动入库；外部 AI 在本机解析（含扫描件视觉识别、AI 解析与范文）。"),
                    self._step("04", "开始做题", "导入完成后进入全真模考：写作、听力、阅读、翻译全部可用。"),
                    frosted_panel(
                        ft.Column(
                            [
                                ft.Text("可导入的题型", size=11.5, weight=ft.FontWeight.W_700, color=INK),
                                ft.Text(
                                    "写作 · 听力 1-25 · 选词填空 26-35 · 段落匹配 36-45 · 仔细阅读 46-55 · 翻译",
                                    size=11.5,
                                    color=MUTED,
                                    style=ft.TextStyle(height=1.55),
                                ),
                            ],
                            spacing=5,
                        ),
                        padding=12,
                        fill=0.42,
                    ),
                    pill("所有文件仅保存在本机", icon=ft.Icons.SHIELD_ROUNDED, bg="#EEF5F2", fg=SUCCESS, size=11.5),
                ],
                spacing=13,
            ),
            padding=16,
            col={"xs": 12, "lg": 4},
        )
        return ft.Column([header, ft.ResponsiveRow([left, right], spacing=16, run_spacing=16)], spacing=16)

    def _bridge_status_row(self) -> ft.Control:
        """v1.4.1：TeleAgent 转交状态区块（含手动刷新键）。

        弹窗关闭后自动轮询即停；此区块常驻导入页，随时手动检测 done 结果并入试卷库。"""
        pending = self._pending_parse_tasks()
        has = bool(pending)
        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            icon_box(
                                ft.Icons.SYNC_ROUNDED if has else ft.Icons.TASK_ALT_ROUNDED,
                                color=INDIGO,
                                bg=INDIGO_LIGHT,
                                size=32,
                                icon_size=15,
                                radius=10,
                            ),
                            ft.Column(
                                [
                                    ft.Text("TeleAgent 转交状态", size=11.5, weight=ft.FontWeight.W_700, color=INK),
                                    ft.Text(
                                        f"{len(pending)} 个解析任务等待中，处理完后点下方按钮即可入库"
                                        if has
                                        else "暂无等待中的解析任务",
                                        size=11,
                                        color=MUTED,
                                    ),
                                ],
                                spacing=1,
                                expand=True,
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    action_button(
                        "检测转交结果并入库",
                        icon=ft.Icons.REFRESH_ROUNDED,
                        variant="secondary",
                        height=36,
                        font_size=11.5,
                        on_click=lambda _e: self._check_teleagent_results(),
                    ),
                ],
                spacing=8,
            ),
            padding=11,
            border_radius=12,
            bgcolor=ft.Colors.with_opacity(0.38, SURFACE),
        )

    def _pending_parse_tasks(self) -> list[dict]:
        """桥 pending 目录中 kind=parse 的导入任务（供状态行与检测提示计数）。"""
        from ..skill_bridge import PENDING, bridge_dir

        tasks: list[dict] = []
        try:
            for path in sorted((bridge_dir(self.store.path.parent) / PENDING).glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8-sig"))
                except Exception:
                    continue
                if data.get("kind") == "parse":
                    tasks.append(data)
        except Exception:
            pass
        return tasks

    def _check_teleagent_results(self) -> None:
        """刷新键：立即检测桥目录，把 done 任务（试卷/成绩）合并入库并刷新提示。"""
        from ..skill_bridge import merge_pending_done

        try:
            n_scores, n_papers, _papers = merge_pending_done(
                self.store, self.app.library, self.store.path.parent
            )
        except Exception:
            traceback.print_exc()
            n_scores, n_papers = 0, 0
        pending = self._pending_parse_tasks()
        if n_papers or n_scores:
            parts = []
            if n_papers:
                parts.append(f"入库 {n_papers} 套试卷")
            if n_scores:
                parts.append(f"回填 {n_scores} 份成绩")
            self.app.notify(
                "检测到 TeleAgent 新结果：" + "、".join(parts) + "。" + ("去「考试」页即可开考。" if n_papers else ""),
                "success",
            )
        else:
            self.app.notify(
                f"暂无新结果：还有 {len(pending)} 个转交任务等待 TeleAgent 处理（可切到 TeleAgent 重发触发语）。"
                if pending
                else "当前没有等待中的转交任务。",
                "info" if pending else "warning",
            )
        try:
            self.app.render()
        except Exception:
            traceback.print_exc()

    def _level_chip(self, level: str, label: str) -> ft.Container:
        active = self.level == level
        return ft.Container(
            content=ft.Text(label, size=11.5, color=WHITE if active else MUTED, weight=ft.FontWeight.W_600),
            padding=ft.Padding.symmetric(horizontal=11, vertical=6),
            bgcolor=TEAL if active else ft.Colors.with_opacity(0.4, SURFACE),
            border_radius=999,
            on_click=lambda _e, lv=level: self._select_level(lv),
            ink=True,
        )

    def _select_level(self, level: str) -> None:
        self.level = level
        self.minutes_value = "125" if level == "CET-4" else "130"
        self.app.render()

    def _upload_row(
        self,
        num: str,
        title: str,
        subtitle: str,
        icon: ft.IconData,
        path: Path | None,
        on_pick,
        *,
        required: bool = False,
    ) -> ft.Control:
        return ft.Row(
            [
                ft.Container(
                    width=28,
                    height=28,
                    border_radius=9,
                    bgcolor=TEAL_LIGHT,
                    alignment=ft.Alignment(0, 0),
                    content=ft.Text(num, size=11, weight=ft.FontWeight.W_700, color=TEAL_DARK),
                ),
                icon_box(icon, color=TEAL, bg=TEAL_LIGHT, size=34, icon_size=16, radius=10),
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(title, size=12.5, weight=ft.FontWeight.W_700, color=INK),
                                pill("必填", bg=DANGER_BG, fg=DANGER, size=9.5) if required else ft.Container(),
                            ],
                            spacing=6,
                        ),
                        ft.Text(
                            path.name if path else subtitle,
                            size=11,
                            color=SUCCESS if path else FAINT,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                    spacing=1,
                    expand=True,
                ),
                text_action("选择", on_pick, icon=ft.Icons.UPLOAD_FILE_ROUNDED, size=11.5),
            ],
            spacing=9,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _step(self, num: str, title: str, desc: str) -> ft.Control:
        return ft.Row(
            [
                ft.Text(num, size=11.5, color=TEAL, weight=ft.FontWeight.W_800),
                ft.Column(
                    [
                        ft.Text(title, size=11.5, weight=ft.FontWeight.W_700, color=INK),
                        ft.Text(desc, size=11, color=MUTED, style=ft.TextStyle(height=1.45)),
                    ],
                    spacing=1,
                    expand=True,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

    async def _pick_pdf(self, answer: bool = False) -> None:
        files = await self.app.file_picker.pick_files(
            dialog_title="选择 PDF",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["pdf"],
            allow_multiple=False,
        )
        if not files:
            return
        path = self._file_path(files[0])
        if not path:
            self.app.notify("无法读取所选文件路径。", "error")
            return
        if answer:
            self.answer_pdf = path
        else:
            self.question_pdf = path
            if not self.name_value.strip():
                self.name_value = path.stem
        self.app.render()

    def _pick_question(self) -> None:
        self.app.page.run_task(self._pick_pdf, False)

    def _pick_answer(self) -> None:
        self.app.page.run_task(self._pick_pdf, True)

    def _pick_audio(self) -> None:
        self.app.page.run_task(self._pick_audio_async)

    async def _pick_audio_async(self) -> None:
        files = await self.app.file_picker.pick_files(
            dialog_title="选择听力音频",
            file_type=ft.FilePickerFileType.AUDIO,
            allow_multiple=False,
        )
        if not files:
            return
        path = self._file_path(files[0])
        if path:
            self.audio = path
            self.app.render()

    def _file_path(self, file: ft.FilePickerFile) -> Path | None:
        if getattr(file, "path", None):
            return Path(file.path)
        if getattr(file, "bytes", None):
            target = self.app.store.path.parent / "uploads" / (file.name or "upload.pdf")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(file.bytes)
            return target
        return None

    def _start_import(self) -> None:
        if self.busy:
            return
        if not self.question_pdf:
            self.app.notify("请先选择真题 PDF。", "warning")
            return
        from ..channel import choose_channel

        choose_channel(
            self.app,
            title="选择试卷导入方式",
            description="将试题 PDF 解析为可考试的标准试卷。TeleAgent 由智能体全程解析；外部配置 AI 在本机直接解析（需已配置 API）。",
            tele_caption="落 TeleAgent 导入任务 → 自动唤醒客户端，触发语已预填剪贴板，粘到 TeleAgent 发送即开始解析；完成后自动入库。",
            ai_caption="用已配置的 OpenAI 兼容接口在本机解析（含扫描件视觉识别、AI 生成解析与范文）。",
            on_teleagent=self._import_via_teleagent,
            on_ai=self._import_via_ai,
        )

    def _import_via_teleagent(self) -> None:
        """v1.4.0：选 TeleAgent 导入——直接落桥任务 + 唤醒客户端（原桥方式）。"""
        from ..skill_bridge import write_parse_task

        name = (self.name_value or "").strip() or self.question_pdf.stem
        try:
            minutes = int((self.minutes_value or "125").strip())
        except ValueError:
            minutes = 125
        minutes = max(30, min(300, minutes))
        try:
            task = write_parse_task(
                self.store.path.parent,
                title=name,
                level=self.level,
                duration_sec=minutes * 60,
                question_pdf=self.question_pdf,
                answer_pdf=self.answer_pdf,
                audio_path=self.audio,
                reason="用户选择 TeleAgent 导入",
            )
        except Exception as exc:
            traceback.print_exc()
            self.app.notify(f"TeleAgent 导入任务创建失败：{exc}", "error")
            return
        self._show_teleagent_bridge_dialog(task, name)

    def _import_via_ai(self) -> None:
        """v1.4.0：选外部 AI 导入——本机 AI 链路（不走本地规则引擎）。"""
        name = (self.name_value or "").strip() or self.question_pdf.stem
        try:
            minutes = int((self.minutes_value or "125").strip())
        except ValueError:
            minutes = 125
        minutes = max(30, min(300, minutes))
        self.busy = True
        self.progress_text.value = "准备导入…"
        self.progress_text.color = TEAL
        self.app.page.run_task(
            self._run_import,
            name,
            minutes,
            bool(self.use_vision_value) and self.app.ai.available,
        )

    async def _run_import(self, name: str, minutes: int, use_vision: bool) -> None:
        dialog_status = ft.Text("准备导入…", size=12, color=INK)
        dialog_bar = progress_track(0, height=7, color=TEAL)
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Row(
                [
                    icon_box(ft.Icons.INFO_OUTLINE_ROUNDED, color=INDIGO, bg=INDIGO_LIGHT, size=36, icon_size=17, radius=11),
                    ft.Text("AI 正在导入试卷", size=18, weight=ft.FontWeight.W_700, color=INK),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self.app._dialog_width(460),
                content=ft.Column(
                    [
                        dialog_status,
                        dialog_bar,
                        ft.Text(
                            "本地解析通常几秒完成；扫描版答案 PDF 的 AI 视觉识别可能需要数分钟。",
                            size=11,
                            color=FAINT,
                            style=ft.TextStyle(height=1.5),
                        ),
                    ],
                    spacing=12,
                ),
            ),
            actions=[],
        )
        self.app.page.show_dialog(dialog)

        def on_progress(message: str, value: float) -> None:
            dialog_status.value = message
            dialog_bar.value = max(0, min(1, value))
            self.progress_text.value = message
            try:
                self.app.page.update()
            except Exception:
                pass

        try:
            paper, _ = await build_imported_paper(
                self.question_pdf,
                title=name,
                level=self.level,
                duration_sec=minutes * 60,
                audio_path=self.audio,
                answer_pdf=self.answer_pdf,
                agent=self.app.ai,
                use_vision=use_vision,
                use_rules=False,
                progress=on_progress,
            )
            on_progress("保存试卷与音频…", 0.99)
            self.app.library.save_imported(paper, audio_source=self.audio, cover_source=None)
            try:
                self.app.page.pop_dialog()
            except Exception:
                pass
            self.app.navigate("exam")
            self.app.notify(f"试卷已导入：{name}", "success")
        except Exception as exc:
            traceback.print_exc()
            # v1.4.0：AI 导入失败不再自动落桥（链路由用户在选项框中显式选择）。
            try:
                self.app.page.pop_dialog()
            except Exception:
                pass
            self.app.notify(f"AI 导入失败：{exc}", "error")
            self.app.notify("可重新点击「开始解析并导入」改选 TeleAgent 处理。", "info")
        finally:
            self.busy = False

    def _show_teleagent_bridge_dialog(self, task: dict, name: str) -> None:
        """桥任务落盘后：自动唤醒 TeleAgent 单轮处理，本页自动轮询合并入库。

        写完任务的瞬间已自动唤醒（剪贴板预填触发语 + deep link 拉起客户端）：
        用户切到 TeleAgent 按 Ctrl+V 回车即开始解析；解析完本页自动检测入库。"""
        from ..skill_bridge import find_teleagent, wake_teleagent

        data_dir = self.store.path.parent
        agent_path = find_teleagent(data_dir)
        wake = wake_teleagent(data_dir, kind="parse")
        task_id = str(task.get("task_id", ""))
        trigger = str(task.get("trigger", "") or "处理四六级导入任务")
        if wake["launched"]:
            status_text = ft.Text(
                f"已唤醒 TeleAgent，等它写回结果（发送触发语：{trigger}）…",
                size=11.5,
                color=INDIGO,
            )
            if wake["clipboard"]:
                step1 = f"任务已落盘（ID {task_id}）；已唤醒 TeleAgent，触发语「{trigger}」已复制到剪贴板"
                step2 = "切到 TeleAgent 窗口，按 Ctrl + V 再回车即可发送，马上开始解析（约 1 分钟）"
            else:
                step1 = f"任务已落盘（ID {task_id}）；已唤醒 TeleAgent"
                step2 = f"在 TeleAgent 中说「{trigger}」即可开始解析（约 1 分钟）"
        else:
            status_text = ft.Text(
                f"未能自动唤醒 TeleAgent：手动发送触发语「{trigger}」即可处理",
                size=11.5,
                color=WARNING,
            )
            step1 = f"任务已落盘（ID {task_id}）：本机未识别到 TeleAgent，可手动打开后发送触发语"
            step2 = f"在 TeleAgent 中说「{trigger}」即可开始解析；未装 TeleAgent 请参考技能安装指引"
        step_rows = ft.Column(
            [
                self._bridge_step("1", step1),
                self._bridge_step("2", step2),
                self._bridge_step("3", "解析完成后本页自动检测并入库，届时弹窗自动关闭、自动跳转 — 无需任何操作"),
            ],
            spacing=6,
        )
        agent_line = (
            ft.Row(
                [
                    icon_box(ft.Icons.CHECK_CIRCLE_ROUNDED, color=SUCCESS, bg=SUCCESS_BG, size=28, icon_size=14, radius=9),
                    ft.Text(
                        f"客户端：{agent_path}（已自动唤醒" + ("，剪贴板已就绪）" if wake["clipboard"] else "）"),
                        size=11.5,
                        color=SUCCESS,
                        expand=True,
                    ),
                ],
                spacing=6,
            )
            if agent_path
            else ft.Container(
                content=ft.Text(
                    "未探测到 TeleAgent 客户端：触发语已复制，可在数据目录写 agent_path.json 指定客户端路径后重试。",
                    size=11.5,
                    color=WARNING,
                ),
                padding=8,
                border_radius=10,
                bgcolor=WARNING_BG,
            )
        )
        actions: list[ft.Control] = [ft.TextButton("知道了", on_click=lambda _e: self._close_dialog())]

        def check_now(_e=None) -> None:
            """v1.4.1：立即检测一次 done 结果（不等 30 秒轮询）。"""
            from ..skill_bridge import merge_pending_done

            try:
                _n_scores, n_papers, _papers = merge_pending_done(self.store, self.app.library, data_dir)
            except Exception:
                traceback.print_exc()
                n_papers = 0
            if n_papers > 0:
                self._bridge_watch_stop = True
                self._close_dialog()
                self.app.notify("TeleAgent 解析完成，试卷已自动入库", "success")
                try:
                    self.app.navigate("exam")
                except Exception:
                    pass
            else:
                try:
                    status_text.value = "刚检测过：TeleAgent 尚未写回结果，可稍后再点「立即检测」"
                    status_text.update()
                except Exception:
                    pass

        actions.insert(0, action_button("立即检测", icon=ft.Icons.REFRESH_ROUNDED, variant="secondary", height=38, font_size=11.5, on_click=check_now))
        if agent_path:
            def open_agent(_e=None) -> None:
                relaunched = wake_teleagent(data_dir, kind="parse")
                self.app.notify(
                    "已再次唤醒 TeleAgent（触发语已重新复制到剪贴板）" if relaunched["launched"] else "唤醒 TeleAgent 失败",
                    "success" if relaunched["launched"] else "error",
                )

            actions.insert(
                0,
                ft.FilledButton(
                    "唤醒 TeleAgent",
                    icon=ft.Icons.SMART_TOY_ROUNDED,
                    on_click=open_agent,
                ),
            )
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=DIALOG_BG,
            shape=ft.RoundedRectangleBorder(radius=24),
            title=ft.Row(
                [
                    icon_box(ft.Icons.SMART_TOY_ROUNDED, color=INDIGO, bg=INDIGO_LIGHT, size=36, icon_size=17, radius=11),
                    ft.Text("已转交 TeleAgent（已自动唤醒）", size=17, weight=ft.FontWeight.W_700, color=INK),
                ],
                spacing=10,
            ),
            content=ft.Container(
                width=self.app._dialog_width(500),
                content=ft.Column(
                    [
                        ft.Text(
                            f"《{name}》本地解析未成功，导入任务 {task_id} 已创建，并已唤醒 TeleAgent。",
                            size=11.5,
                            color=INK_SOFT,
                        ),
                        step_rows,
                        status_text,
                        agent_line,
                    ],
                    spacing=12,
                    tight=True,
                ),
            ),
            actions=actions,
            actions_alignment=ft.MainAxisAlignment.END,
        )
        try:
            self.app.page.show_dialog(dialog)
        except Exception:
            pass
        # 后台自动轮询：任务写回 done 后自动合并入库、关弹窗、跳转（全无需人工）
        self._bridge_watch_stop = False
        try:
            self.app.page.run_task(self._watch_bridge_done, task_id, status_text)
        except Exception:
            traceback.print_exc()

    async def _watch_bridge_done(self, task_id: str, status_text: ft.Text) -> None:
        """每 30 秒检查桥目录，TeleAgent 写回 done 后自动合并入库并关弹窗。"""
        import asyncio

        from ..skill_bridge import DONE, bridge_dir, merge_pending_done

        data_dir = self.store.path.parent
        done_path = bridge_dir(data_dir) / DONE / (task_id + ".json")
        for attempt in range(1, 241):  # 最多持续约 2 小时
            await asyncio.sleep(30)
            if getattr(self, "_bridge_watch_stop", True):
                return
            if done_path.is_file():
                try:
                    n_scores, n_papers, _papers = merge_pending_done(self.store, self.app.library, data_dir)
                except Exception:
                    traceback.print_exc()
                    n_papers = 0
                self._bridge_watch_stop = True
                self._close_dialog()
                if n_papers > 0:
                    self.app.notify("TeleAgent 解析完成，试卷已自动入库", "success")
                    try:
                        self.app.navigate("exam")
                    except Exception:
                        pass
                else:
                    self.app.notify("TeleAgent 已处理该导入任务（详情见任务结果）", "info")
                return
            if not done_path.parent.parent.exists():
                return  # 数据目录被移除等异常：退出轮询
            try:
                status_text.value = f"等待 TeleAgent 写回结果…（已等待 {attempt * 30 // 60} 分钟；若 TeleAgent 未发送触发语，切过去按 Ctrl+V 回车即可）"
                status_text.update()
            except Exception:
                return  # 弹窗已关闭：停止轮询

    def _bridge_step(self, num: str, text: str) -> ft.Control:
        return ft.Row(
            [
                ft.Container(
                    width=18,
                    height=18,
                    border_radius=6,
                    bgcolor=INDIGO_LIGHT,
                    alignment=ft.Alignment(0, 0),
                    content=ft.Text(num, size=11, weight=ft.FontWeight.W_700, color=INDIGO),
                ),
                ft.Text(text, size=11.5, color=INK_SOFT, expand=True),
            ],
            spacing=7,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

    def _close_dialog(self) -> None:
        self._bridge_watch_stop = True
        try:
            self.app.page.pop_dialog()
        except Exception:
            pass
