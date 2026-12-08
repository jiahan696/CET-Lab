"""v1.4.0 新功能单测：词库加载/检索/导出、双通道导入参数、AI 单词增强解析。"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cetapp import vocab  # noqa: E402
from cetapp.ai_agent import AIAgentClient, extract_json_object, provider_preset_models  # noqa: E402
from cetapp.pdf_import import build_imported_paper  # noqa: E402


class VocabTest(unittest.TestCase):
    def test_assets_present(self):
        self.assertTrue((vocab.vocab_assets_dir() / "vocab-cet4.csv").is_file())
        self.assertTrue((vocab.vocab_assets_dir() / "vocab-cet6.csv").is_file())

    def test_entries_count(self):
        """v1.4.1：核心词库保留 + ECDICT 大纲词扩充（四级 4031 / 六级 2605）。"""
        four, six = vocab.entries("CET4"), vocab.entries("CET6")
        self.assertEqual(len(four), 4031)
        self.assertEqual(len(six), 2605)
        self.assertTrue(all(e.level == "CET4" for e in four))
        first = four[0]
        self.assertEqual(first.term, "abandon")
        self.assertEqual(first.freq, "高频")  # 存量核心词条字段未动
        # 大纲扩充词条在库（v1.4.0 未收录的常用词）
        added = vocab.lookup("absence")
        self.assertIsNotNone(added)
        self.assertIn("缺席", added.translation)
        self.assertEqual(added.freq, "大纲")
        self.assertIn("", "")  # sanity

    def test_lookup_and_prefix(self):
        e = vocab.lookup("ABANDON")
        self.assertIsNotNone(e)
        self.assertEqual(e.term, "abandon")
        self.assertIn("放弃", e.translation)
        self.assertIsNone(vocab.lookup("zzzzzzz-not-a-word"))
        hits = vocab.prefix_search("ab", limit=5)
        self.assertTrue(hits)
        self.assertTrue(all(h.term.lower().startswith("ab") for h in hits))
        self.assertLessEqual(len(hits), 5)

    def test_top_frequency_1500(self):
        rows = vocab.top_frequency("CET4", 1500)
        self.assertEqual(len(rows), 1500)
        # 高频全量在前（四级高频 1260）；扩充大纲词排最后，不挤占高频榜
        self.assertEqual(sum(1 for e in rows if e.freq == "高频"), 1260)
        self.assertEqual(rows[0].freq, "高频")
        self.assertEqual(rows[1259].freq, "高频")
        six = vocab.top_frequency("CET6", 1500)
        self.assertEqual(len(six), 1500)  # v1.4.1 起六级总量 2605 ≥ 1500
        self.assertEqual(sum(1 for e in six if e.freq == "高频"), 469)
        self.assertNotIn("大纲", [r.freq for r in rows], msg="四级 top1500 不应含大纲词")

    def test_export_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            p_all = vocab.export_csv(Path(tmp), "CET4")
            self.assertIsNotNone(p_all)
            lines = p_all.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(lines), 4032)  # header + 4031
            self.assertIn("单词", lines[0])
            p_top = vocab.export_csv(Path(tmp), "CET6", top=1500, label="cet6-hi1500")
            self.assertIsNotNone(p_top)
            top_lines = p_top.read_text(encoding="utf-8-sig").splitlines()
            self.assertEqual(len(top_lines), 1501)  # header + 1500
            self.assertIn("cet6-hi1500", p_top.name)

    def test_stats(self):
        stats = vocab.stats()
        self.assertEqual(stats["CET4_total"], 4031)
        self.assertEqual(stats["CET6_total"], 2605)
        self.assertEqual(stats["CET6_high"], 469)


class ImportChannelTest(unittest.TestCase):
    def test_use_rules_false_requires_ai(self):
        """选「外部 AI」通道（use_rules=False）且 AI 不可用：直接报错引导改选 TeleAgent。"""
        fixture = Path(__file__).parent / "fixtures" / "demo_paper.json"
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "q.pdf"
            pdf.write_bytes(fixture.read_bytes())  # 内容不重要，会在 AI 检查处提前抛错
            with self.assertRaises(ValueError) as ctx:
                asyncio.run(
                    build_imported_paper(
                        pdf,
                        title="t",
                        level="CET-4",
                        duration_sec=60,
                        agent=None,  # None/不可用 → 应立即抛错
                        use_rules=False,
                    )
                )
            self.assertIn("外部 AI 未配置", str(ctx.exception))

    def test_use_rules_true_without_ai_still_reports_engine_gap(self):
        """旧默认（use_rules=True）维护既有行为：规则引擎跑完失败后（AI 不可用）报解析失败。"""
        fixture = Path(__file__).parent / "fixtures" / "demo_paper.json"
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "q.pdf"
            pdf.write_bytes(fixture.read_bytes())
            with self.assertRaises(ValueError):
                asyncio.run(
                    build_imported_paper(
                        pdf,
                        title="t",
                        level="CET-4",
                        duration_sec=60,
                        agent=None,
                        use_rules=True,
                    )
                )


class WordDetailsParseTest(unittest.TestCase):
    def test_extract_json_object_for_word_details(self):
        raw = '```json\n{"example_en":"He abandoned the car.","example_cn":"他弃车而去。","derivatives":[{"word":"abandonment","pos":"n.","meaning":"抛弃"}]}\n```'
        data = extract_json_object(raw)
        self.assertEqual(data["example_en"], "He abandoned the car.")
        self.assertEqual(data["derivatives"][0]["word"], "abandonment")


class AiNotesDigestTest(unittest.TestCase):
    def test_paper_digest_and_error_digest(self):
        from cetapp.ai_notes import _error_digest, _paper_digest

        paper = {
            "paper": {"id": "p1", "title": "T", "level": "CET-4"},
            "writing": {"prompt": "Write an essay."},
            "listening": {"sections": [{"questions": [
                {"number": 1, "question": "q", "options": ["a", "b", "c", "d"], "answers": ["A"]}
            ]}]},
            "reading": {"passages": [{
                "title": "Section A", "material": "mat",
                "questions": [{"number": 26, "question": "stem", "options": ["x", "y", "z", "w"], "answers": ["X"]}],
            }]},
            "translation": {"prompt": "中文原文"},
        }
        digest = _paper_digest(paper)
        self.assertIn("Write an essay.", digest)
        self.assertIn("[听力 L1]", digest)
        self.assertIn("中文原文", digest)

        rows = [{
            "number": "12", "category": "listening", "question": "q", "options": ["a", "b"],
            "answers": ["A"], "last_answer": ["B"], "wrong_count": 2, "material": "m",
        }]
        ed = _error_digest(rows)
        self.assertIn("[12 · listening", ed)


class ProviderPresetModelsTest(unittest.TestCase):
    """v1.4.1：AI 设置的 URL → 预设模型匹配（域名级，容错写法差异）。"""

    def test_teleai_maas_preset(self):
        models = provider_preset_models("https://api-maas.teleai.com.cn/v1")
        self.assertTrue(models)
        self.assertIn("Xing4.1-Preview", models)
        self.assertIn("TeleChat3-438B-A24B", models)
        self.assertIn("Xing4.0-29B-A4B", models)

    def test_matches_scheme_and_slash_variants(self):
        bare = provider_preset_models("api.deepseek.com/v1")
        full = provider_preset_models("https://api.deepseek.com/v1/")
        self.assertIn("deepseek-chat", bare)
        self.assertEqual(bare, full)
        self.assertIn("kimi-k2-turbo-preview", provider_preset_models("https://api.moonshot.cn/v1"))

    def test_unknown_or_empty_returns_none(self):
        self.assertIsNone(provider_preset_models("https://example.com/v1"))
        self.assertIsNone(provider_preset_models(""))
        self.assertIsNone(provider_preset_models("localhost:11434/v1"))

    def test_returns_defensive_copy(self):
        first = provider_preset_models("https://api.deepseek.com/v1")
        if first:
            first.append("mutated")
        second = provider_preset_models("https://api.deepseek.com/v1")
        self.assertNotIn("mutated", second or [])


    def test_all_preset_models_merged_with_labels(self):
        """v1.4.1：AI 设置直接给全量预设下拉（含 TeleAI 星辰三件套与标注）。"""
        from cetapp.ai_agent import all_preset_models

        merged = all_preset_models()
        names = [m for m, _ in merged]
        self.assertIn("Xing4.1-Preview", names)
        self.assertIn("TeleChat3-438B-A24B", names)
        self.assertIn("deepseek-chat", names)
        labels = dict(merged)
        self.assertEqual(labels["Xing4.1-Preview"], "星辰")
        self.assertEqual(labels["deepseek-chat"], "DeepSeek")
        self.assertEqual(len(names), len(set(names)), "全部预设模型应去重")


if __name__ == "__main__":
    unittest.main()
