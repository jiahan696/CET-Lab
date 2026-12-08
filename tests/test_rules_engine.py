"""Rules-engine tests: structure parsing, gaps policy, no-listening papers, converter."""
from __future__ import annotations

import json
import unittest
from typing import Any

from cetapp.paperlib import paper_questions, score_paper
from cetapp.rules_engine import (
    build_quiz_data,
    check_quiz_data,
    parse_text_to_paper,
    split_passages,
    to_paper_json,
)

LETTERS = "ABCDEFGHIJKLMNO"


def _answer_for(n: int) -> str:
    if n <= 25:  # listening
        return "ABCD"[(n - 1) % 4]
    if n <= 35:  # banked cloze
        return LETTERS[(n - 26) % 15]
    if n <= 45:  # paragraph matching
        return LETTERS[(n - 36) % 10]
    return "ABCD"[(n - 46) % 4]


ANSW = [_answer_for(n) for n in range(1, 56)]


def _keys_grid(*, with_listening: bool = True) -> list[str]:
    out: list[str] = []
    if with_listening:
        for row in range(5):
            lo, hi = row * 11 + 1, row * 11 + 11
            out.append(" ".join(str(n) for n in range(lo, hi + 1)))
            out.append(" ".join(ANSW[lo - 1 : hi]))
    else:
        for row in range(3):
            lo, hi = 26 + row * 10, 26 + row * 10 + 9
            out.append(" ".join(str(n) for n in range(lo, hi + 1)))
            out.append(" ".join(ANSW[lo - 1 : hi]))
    return out


def _cloze_article() -> str:
    parts = []
    for n in range(26, 36):
        parts.append("Sentence %d ___%d___ ends the point." % (n, n))
    return " ".join(parts)


BANK_WORDS = [chr(65 + i) + "word" + str(i + 1) for i in range(15)]


def build_synthetic_paper(*, with_listening: bool = True) -> str:
    lines: list[str] = []
    lines.append("大学英语六级考试 2025年6月真题(第一套)")
    lines.append("Part I Writing (30 minutes)")
    lines.append(
        "Directions: For this part, you are allowed 30 minutes to write an essay on technology. "
        "You should write at least 150 words but no more than 200 words."
    )
    if with_listening:
        lines.append("Part II Listening Comprehension (30 minutes)")
        lines.append("Section A")
        lines.append("Directions: In this section, you will hear some conversations and passages.")
        for n in range(1, 26):
            lines.append(
                "%d. What does item %d refer to?    A. Alpha choice for %d    "
                "B. Beta choice for %d    C. Gamma choice for %d    D. Delta choice for %d"
                % (n, n, n, n, n, n)
            )
    lines.append("Part III Reading Comprehension (40 minutes)")
    lines.append("Section A")
    lines.append(
        "Directions: In this section, there is a passage with ten blanks. "
        "You are required to select one word for each blank from a word bank. "
        "You may not use any of the words in the bank more than once."
    )
    lines.append(_cloze_article())
    for i in range(0, 15, 2):
        pair = "    ".join(
            "%s. %s" % (chr(65 + j), BANK_WORDS[j]) for j in range(i, min(i + 2, 15))
        )
        lines.append(pair)
    lines.append("Section B")
    for p in range(10):
        lines.append("%s) Paragraph %s discusses topic %d in the reading passage."
                     % (chr(65 + p), chr(65 + p), p + 1))
    for n in range(36, 46):
        lines.append("%d. Matching statement number %d is about the passage." % (n, n))
    lines.append("Section C")
    lines.append("Passage One")
    lines.append("Questions 46 to 50 are based on the following passage.")
    lines.append("First paragraph of passage one about research and findings.")
    lines.append("")
    lines.append("Second paragraph of passage one explaining the method.")
    for n in range(46, 51):
        lines.append(
            "%d. Why does the author mention detail %d?    A. First reason %d    "
            "B. Second reason %d    C. Third reason %d    D. Fourth reason %d"
            % (n, n, n, n, n, n)
        )
    lines.append("Passage Two")
    lines.append("Questions 51 to 55 are based on the following passage.")
    lines.append("First paragraph of passage two about economy and society.")
    lines.append("")
    lines.append("Second paragraph of passage two giving the conclusion.")
    for n in range(51, 56):
        lines.append(
            "%d. What can be inferred about subject %d?    A. Inference one %d    "
            "B. Inference two %d    C. Inference three %d    D. Inference four %d"
            % (n, n, n, n, n, n)
        )
    lines.append("Part IV Translation (30 minutes)")
    lines.append("Directions: For this part, you are allowed 30 minutes to translate a passage.")
    lines.append("中国的科技创新近年来取得了巨大的成就。")
    lines.append("人工智能正在改变人们的日常生活方式。")
    lines.append("KEYS")
    lines.extend(_keys_grid(with_listening=with_listening))
    return "\n".join(lines) + "\n"


class BuildQuizDataTests(unittest.TestCase):
    def test_complete_paper_builds_quiz_data(self) -> None:
        data, gaps, stats = build_quiz_data(
            build_synthetic_paper(), "", "CET6", "Synthetic Paper"
        )
        self.assertEqual(gaps, [])
        self.assertIsNotNone(data)
        assert data is not None
        self.assertEqual(data["meta"]["total"], 55)
        self.assertEqual(len(data["ANSW"]), 55)
        self.assertEqual(len(data["LISTEN"]), 25)
        self.assertEqual(len(data["RC"]), 10)
        self.assertEqual(len(data["MATCH"]), 10)
        self.assertEqual(len(data["BANK"]), 15)
        self.assertEqual(data["ANSW"], ANSW)
        self.assertEqual(data["RC"][0][0], "Why does the author mention detail 46?")
        self.assertEqual(
            data["LISTEN"][0],
            ["Alpha choice for 1", "Beta choice for 1", "Gamma choice for 1", "Delta choice for 1"],
        )

    def test_missing_option_is_reported_as_gap(self) -> None:
        text = build_synthetic_paper().replace(
            "C. Gamma choice for 7", "extra fragment without letter", 1
        )
        data, gaps, stats = build_quiz_data(text, "", "CET6", "Synthetic Paper")
        self.assertIsNone(data)
        option_gap = next(g for g in gaps if g["type"] == "options" and g["no"] == 7)
        self.assertIn("C", option_gap["reason"])
        self.assertTrue(option_gap["line"] > 0)

    def test_missing_answer_key_is_reported(self) -> None:
        text = build_synthetic_paper().replace("KEYS", "ANSWERS", 1)
        data, gaps, stats = build_quiz_data(text, "", "CET6", "Synthetic Paper")
        self.assertIsNone(data)
        self.assertTrue(any(g["type"] == "answers" for g in gaps))

    def test_check_quiz_data_samples_keys_grid(self) -> None:
        data, _g, _s = build_quiz_data(build_synthetic_paper(), "", "CET6", "Synthetic Paper")
        assert data is not None
        self.assertEqual(check_quiz_data(data, build_synthetic_paper()), [])
        wrong = dict(data)
        wrong = {**data, "ANSW": list(data["ANSW"])}
        wrong["ANSW"][6] = "A" if wrong["ANSW"][6] != "A" else "B"
        self.assertTrue(check_quiz_data(wrong, build_synthetic_paper()))

    def test_no_listening_paper_passes(self) -> None:
        text = build_synthetic_paper(with_listening=False)
        data, gaps, stats = build_quiz_data(text, "", "CET6", "Synthetic Paper")
        self.assertEqual(gaps, [])
        assert data is not None
        self.assertEqual(data["LISTEN"], [])
        self.assertTrue(stats["listenAbsent"])
        # 26-55 answers complete, 1-25 left blank without blocking
        self.assertEqual(data["ANSW"][25:], ANSW[25:])
        self.assertEqual(data["ANSW"][:25], [""] * 25)
        fails = check_quiz_data(data, text)
        self.assertEqual(fails, [])


class ConverterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.paper_text = build_synthetic_paper()
        cls.data, cls.gaps, cls.stats = build_quiz_data(
            cls.paper_text, "", "CET6", "Synthetic Paper"
        )
        assert cls.data is not None
        cls.passages, cls.warns = split_passages(cls.paper_text)

    def test_passages_extracted(self) -> None:
        self.assertIn("technology", self.passages["writingPrompt"].lower())
        self.assertIn("150 words", self.passages["writingPrompt"])
        self.assertIn("[[26]]", self.passages["cloze"]["article"])
        self.assertEqual(len(self.passages["match"]["paragraphs"]), 10)
        self.assertEqual(len(self.passages["rc"]), 2)
        self.assertIn("取得了", self.passages["translation"])

    def test_paper_json_converts_and_scores(self) -> None:
        paper = to_paper_json(
            self.data, self.passages,
            title="Synthetic Paper", level="CET6",
            duration_sec=130 * 60, audio_name="listening.mp3",
        )
        self.assertEqual(paper["schema"], "cet-glass-paper/v1")
        self.assertTrue(paper["paper"]["has_listening"])
        questions = paper_questions(paper)
        self.assertEqual(len(questions), 55)
        answers = {q["id"]: list(q["answers"]) for q in questions}
        result = score_paper(
            paper, answers,
            writing={"score_106": 106.5, "score_15": 15},
            translation={"score_106": 106.5, "score_15": 15},
        )
        self.assertEqual(result["correct"], 55)
        self.assertAlmostEqual(result["score"], 710.0, places=1)
        # Section A material keeps blank markers in the legacy display style.
        sec_a = paper["reading"]["passages"][0]
        self.assertIn("___26___", sec_a["material"])
        self.assertEqual(len(sec_a["bank"]), 15)
        # Section B bank carries paragraph hints.
        sec_b = paper["reading"]["passages"][1]
        self.assertEqual(sec_b["display"], "paragraph_matching")
        self.assertTrue(sec_b["bank"])
        # RC passages keep their material.
        rc1 = paper["reading"]["passages"][2]
        self.assertIn("passage one", rc1["material"].lower())

    def test_parse_text_to_paper_end_to_end(self) -> None:
        paper, gaps, info = parse_text_to_paper(
            self.paper_text,
            title="Synthetic Paper", level="CET-6", duration_sec=130 * 60,
        )
        self.assertEqual(gaps, [])
        self.assertIsNotNone(paper)
        assert paper is not None
        self.assertEqual(paper["paper"]["level"], "CET-6")
        self.assertEqual(len(paper_questions(paper)), 55)
        # 完整题统计口径与技能侧一致：listen 25 + rc 10 + match 10（选词空由 ANSW 覆盖）
        self.assertEqual(info["stats"]["complete"], 45)

    def test_parse_text_to_paper_gaps_stop_no_fabrication(self) -> None:
        broken = build_synthetic_paper().replace(
            "D. Delta choice for 3", "fragment without letter marker", 1
        )
        paper, gaps, info = parse_text_to_paper(
            broken, title="Synthetic Paper", level="CET-6", duration_sec=130 * 60,
        )
        self.assertIsNone(paper)
        self.assertTrue(any(g["type"] == "options" and g["no"] == 3 for g in gaps))


if __name__ == "__main__":
    unittest.main()
