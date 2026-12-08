"""Import bridge tests: ImportPaperView must expose store and fall back to the
TeleAgent parse bridge on any import failure (the v1.2.0 bug shipped a view
without ``self.store`` and the bridge write itself crashed). v1.2.2 adds the
fast-path to the bridge (no legacy re-parse when AI is unavailable), engine
timeouts, and TeleAgent client detection."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cetapp.skill_bridge import find_teleagent, list_pending_tasks
from cetapp.store import Store


class _StubPage:
    def __init__(self) -> None:
        self.dialogs: list[object] = []

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> None:
        if self.dialogs:
            self.dialogs.pop()

    def update(self) -> None:  # pragma: no cover
        pass

    def run_task(self, coro, *args) -> None:  # pragma: no cover
        # v1.2.3 转桥后启动 done 轮询；单测中不真正运行，只吞掉调用
        try:
            coro.close()
        except Exception:
            pass


class _StubAI:
    available = False


class _StubApp:
    """ImportPaperView 依赖 app.store / app.ai / app.page / app.notify。"""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.ai = _StubAI()
        self.page = _StubPage()
        self.notifications: list[tuple[str, str]] = []

    def _dialog_width(self, preferred: int = 420) -> int:
        return preferred

    def notify(self, message: str, tone: str = "info") -> None:
        self.notifications.append((tone, message))


class ImportPaperViewBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.store = Store(self.data_dir / "user_data.json")
        self.app = _StubApp(self.store)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _view(self):
        from cetapp.views.import_paper import ImportPaperView

        view = ImportPaperView(self.app)
        view.question_pdf = self.data_dir / "question.pdf"
        view.level = "CET-6"
        return view

    def test_view_exposes_store(self) -> None:
        view = self._view()
        self.assertIs(view.store, self.store)

    def test_failed_import_reports_and_keeps_clean_for_rechoice(self):
        """v1.4.0：AI 导入失败不自动落桥——提示改选 TeleAgent，任务目录保持干净。"""
        view = self._view()
        from cetapp.views import import_paper as import_paper_mod

        broken = mock.patch.object(
            import_paper_mod,
            "build_imported_paper",
            new_callable=mock.AsyncMock,
            side_effect=RuntimeError("boom: scanned pdf"),
        )
        with broken:
            asyncio.run(view._run_import("Scanned Paper", 130, False))
        pending = list_pending_tasks(self.data_dir, kind="parse")
        self.assertEqual(pending, [])
        messages = " ".join(msg for _, msg in self.app.notifications)
        self.assertIn("AI 导入失败", messages)
        self.assertIn("boom: scanned pdf", messages)
        self.assertIn("改选 TeleAgent", messages)
        self.assertFalse(view.busy)
        # 不弹桥引导框（链路由用户重新选择）
        self.assertEqual(len(self.app.page.dialogs), 0)

    def test_teleagent_channel_creates_parse_task_and_dialog(self):
        """v1.4.0：选 TeleAgent 通道——立即落桥任务 + 唤醒 + 桥引导框（原方式）。"""
        view = self._view()
        dont_wake = mock.patch(
            "cetapp.skill_bridge.wake_teleagent",
            return_value={"launched": False, "method": "", "clipboard": False, "exe": "", "trigger": "处理四六级导入任务"},
        )
        with dont_wake:
            view._import_via_teleagent()
        self.assertEqual(view.name_value, "")
        pending = list_pending_tasks(self.data_dir, kind="parse")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["paper"]["level"], "CET-6")
        self.assertEqual(pending[0]["files"]["question_pdf"], str(self.data_dir / "question.pdf"))
        self.assertEqual(pending[0]["trigger"], "处理四六级导入任务")
        self.assertIn("用户选择 TeleAgent 导入", pending[0]["reason"])
        self.assertEqual(len(self.app.page.dialogs), 1)

    def test_bridge_failure_reports_not_silent(self) -> None:
        """极端情况下（AI 链路也抛错），用户必须看到失败提示而非静默。"""
        view = self._view()
        from cetapp.views import import_paper as import_paper_mod

        broken_import = mock.patch.object(
            import_paper_mod,
            "build_imported_paper",
            new_callable=mock.AsyncMock,
            side_effect=RuntimeError("boom"),
        )
        with broken_import:
            asyncio.run(view._run_import("Scanned Paper", 125, False))
        messages = " ".join(msg for _, msg in self.app.notifications)
        self.assertIn("AI 导入失败", messages)
        self.assertIn("boom", messages)
        self.assertEqual(list_pending_tasks(self.data_dir, kind="parse"), [])
        self.assertEqual(len(self.app.page.dialogs), 0)


class ImportFastPathTests(unittest.TestCase):
    """AI 不可用 + 规则引擎失败 → 快速抛错转桥（不再跑注定失败的旧链路）。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_no_ai_failure_raises_fast_without_legacy_reparse(self) -> None:
        from cetapp import pdf_import
        from cetapp.ai_agent import AIAgentClient

        fake_pdf = self.data_dir / "scan.pdf"
        fake_pdf.write_bytes(b"%PDF-fake")
        agent = AIAgentClient(self.data_dir / "ai_config.json")
        self.assertFalse(agent.available)
        with mock.patch.object(
            pdf_import.rules_engine,
            "parse_pdf_to_paper",
            side_effect=RuntimeError("no text layer"),
        ), mock.patch.object(
            pdf_import,
            "extract_pdf_text",
            side_effect=AssertionError("legacy path must be skipped when AI unavailable"),
        ):
            with self.assertRaises(ValueError) as ctx:
                asyncio.run(
                    pdf_import.build_imported_paper(
                        fake_pdf,
                        title="Scan",
                        level="CET-6",
                        duration_sec=7800,
                        agent=agent,
                    )
                )
        self.assertIn("改选 TeleAgent", str(ctx.exception))

    def test_rules_engine_timeout_is_bounded(self) -> None:
        import time as _time

        from cetapp import pdf_import
        from cetapp.ai_agent import AIAgentClient

        fake_pdf = self.data_dir / "slow.pdf"
        fake_pdf.write_bytes(b"%PDF-fake")
        agent = AIAgentClient(self.data_dir / "ai_config.json")

        def slow_parse(*_args, **_kwargs):
            _time.sleep(1.5)
            return None, [], {}

        with mock.patch.object(
            pdf_import.rules_engine, "parse_pdf_to_paper", side_effect=slow_parse
        ), mock.patch.object(pdf_import, "RULES_TIMEOUT_SEC", 0.2):
            with self.assertRaises(ValueError) as ctx:
                asyncio.run(
                    pdf_import.build_imported_paper(
                        fake_pdf,
                        title="Slow",
                        level="CET-6",
                        duration_sec=7800,
                        agent=agent,
                    )
                )
        self.assertIn("改选 TeleAgent", str(ctx.exception))
        # 超时被归因为 engine gap（详情附在报错里），而不是无限等待
        self.assertIn("超时", str(ctx.exception))


class TeleAgentDetectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_agent_path_json_override_wins(self) -> None:
        fake_exe = self.data_dir / "TeleAgent.exe"
        fake_exe.write_bytes(b"MZ")
        (self.data_dir / "agent_path.json").write_text(
            '{"path": "%s"}' % fake_exe.as_posix(), encoding="utf-8"
        )
        found = find_teleagent(self.data_dir)
        self.assertIsNotNone(found)
        self.assertEqual(Path(found), fake_exe)

    def test_agent_path_json_invalid_falls_back(self) -> None:
        (self.data_dir / "agent_path.json").write_text(
            '{"path": "Z:/nowhere/TeleAgent.exe"}', encoding="utf-8"
        )
        # 自定义路径无效 → 继续探测常见位置；本机真装了 TeleAgent（测试环境）
        found = find_teleagent(self.data_dir)
        self.assertTrue(found is None or found.is_file())

    def test_bom_in_agent_path_json_is_tolerated(self) -> None:
        fake_exe = self.data_dir / "TeleAgent.exe"
        fake_exe.write_bytes(b"MZ")
        (self.data_dir / "agent_path.json").write_bytes(
            b"\xef\xbb\xbf" + ('{"path": "%s"}' % fake_exe.as_posix()).encode("utf-8")
        )
        found = find_teleagent(self.data_dir)
        self.assertIsNotNone(found)
        self.assertEqual(Path(found), fake_exe)

    def test_machine_detection_finds_real_client(self) -> None:
        # 本机安装了 TeleAgent（E:\Program Files\TeleAgent\TeleAgent.exe）
        found = find_teleagent()
        self.assertIsNotNone(found, "本机应探测到 TeleAgent 客户端")
        self.assertTrue(found.is_file())
        self.assertEqual(found.name, "TeleAgent.exe")


if __name__ == "__main__":
    unittest.main()
