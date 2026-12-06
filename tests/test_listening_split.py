from __future__ import annotations

import unittest

from cetapp.listening_split import (
    GAP_SEC,
    clamp_range,
    segments_stale,
    MAX_ITEM_SEC,
    MIN_ITEM_SEC,
    SCHEMA,
    build_document,
    build_items,
    classify_role,
    cue_of,
    delete_item,
    is_question_cue,
    items_from_document,
    merge_with_next,
    normalize_lines,
    playback_action,
    playback_range,
    rename_item,
    set_end,
    set_start,
    split_item_at,
    validate,
)


def lines(*rows: tuple[float, float, str]) -> list[dict]:
    return normalize_lines([{"start": s, "end": e, "text": t} for s, e, t in rows])


REAL_CET6 = [
    (0.8, 9.2, "College English Test Band 6 Part 2 Listening Comprehension Section A Directions."),
    (9.2, 35.1, "In this section, you will hear two long conversations."),
    (35.1, 37.2, "Conversation 1"),
    (37.2, 147.0, "Thank you for meeting with me, Stephen, at such short notice."),
    (147.0, 151.9, "Questions 1-4 are based on the conversation you have just heard."),
    (151.9, 223.0, "Question 1. What does the woman say she will do?"),
    (223.0, 225.0, "Conversation 2"),
    (225.0, 342.9, "Next, we have a special science-related news story."),
    (342.9, 427.1, "Questions 5 to 8 are based on the conversation you have just heard."),
    (427.1, 458.5, "Section B Directions. In this section you will hear two passages."),
    (458.5, 460.5, "Passage 1."),
    (460.5, 594.9, "Dietary guidelines form the basis for nutrition advice."),
    (594.9, 654.4, "Questions 9-11 are based on the passage you have just heard."),
    (654.4, 782.5, "Passage 2. Believe it or not, human creativity benefits from constraints."),
    (782.5, 801.8, "Questions 12 to 15 are based on the passage you have just heard."),
    (881.8, 883.8, "Recording 1."),
    (883.8, 1058.3, "Different people use different strategies for managing conflicts."),
    (1058.3, 1078.3, "Questions 16-18 are based on the recording you have just heard."),
    (1118.0, 1119.5, "Recording 2"),
    (1119.5, 1298.9, "The genetic code of all 1.5 million known species."),
]


class CueTests(unittest.TestCase):
    def test_recognises_real_announcements(self) -> None:
        self.assertEqual(cue_of("Conversation 1"), ("conversation", "Conversation 1"))
        self.assertEqual(cue_of("Conversation One"), ("conversation", "Conversation 1"))
        self.assertEqual(cue_of("Passage 2. Believe it or not"), ("passage", "Passage 2"))
        self.assertEqual(cue_of("Recording 3."), ("recording", "Recording 3"))
        self.assertEqual(cue_of("conversation 2"), ("conversation", "Conversation 2"))

    def test_ignores_directions_and_speech(self) -> None:
        self.assertIsNone(cue_of("In this section you will hear two long conversations."))
        self.assertIsNone(cue_of("Section A, Directions."))
        self.assertIsNone(cue_of("Thank you for meeting with me, Stephen."))

    def test_question_cues(self) -> None:
        self.assertTrue(is_question_cue("Questions 1-4 are based on the conversation you have just heard."))
        self.assertTrue(is_question_cue("Questions 5 to 8 are based on the conversation."))
        self.assertTrue(is_question_cue("Question 1. What does the woman say she will do?"))
        self.assertFalse(is_question_cue("Conversation 1"))

    def test_roles(self) -> None:
        self.assertEqual(classify_role("Conversation 1"), "narration")
        self.assertEqual(classify_role("Section A, Directions."), "narration")
        self.assertEqual(classify_role("Question 3. What is the man's attitude?"), "question")
        self.assertEqual(classify_role("Thank you for meeting with me."), "speech")


class BuildItemsTests(unittest.TestCase):
    def test_real_cet6_shape(self) -> None:
        items = build_items(lines(*REAL_CET6))
        self.assertEqual(
            [i["label"] for i in items],
            ["Conversation 1", "Conversation 2", "Passage 1", "Passage 2", "Recording 1", "Recording 2"],
        )
        first = items[0]
        self.assertAlmostEqual(first["start"], 35.1, places=2)
        self.assertAlmostEqual(first["end"], 223.0, places=2)
        self.assertAlmostEqual(first["question_start"], 147.0, places=2)
        self.assertAlmostEqual(first["question_end"], 223.0, places=2)
        self.assertAlmostEqual(items[2]["start"], 458.5, places=2)
        self.assertEqual([i["index"] for i in items], list(range(1, len(items) + 1)))
        self.assertEqual(len({i["id"] for i in items}), len(items))
        self.assertTrue(all(i["source"] == "auto" for i in items))

    def test_cues_before_first_item_are_ignored(self) -> None:
        items = build_items(lines(*REAL_CET6))
        self.assertGreater(items[0]["start"], 20.0)

    def test_no_cues_falls_back_to_gaps(self) -> None:
        rows: list[tuple[float, float, str]] = []
        t = 0.0
        for n in range(12):
            rows.append((t, t + 18.0, f"Plain sentence number {n} about study habits."))
            t += 18.0 + GAP_SEC + 1.0
        items = build_items(lines(*rows))
        self.assertGreaterEqual(len(items), 2)
        self.assertTrue(all(i["kind"] == "unknown" for i in items))

    def test_directions_only_yields_no_items(self) -> None:
        items = build_items(
            lines(
                (0.0, 9.0, "Section A, Directions."),
                (9.0, 20.0, "In this section, you will hear two long conversations."),
            )
        )
        self.assertEqual(items, [])

    def test_empty_input(self) -> None:
        self.assertEqual(build_items([]), [])

    def test_short_tail_is_merged(self) -> None:
        items = build_items(
            lines(
                (0.0, 3.0, "Conversation 1"),
                (3.0, 90.0, "A long stretch of speech that fills the body of the item."),
                (90.0, 95.0, "Conversation 2"),
            )
        )
        # 第二个 cue 距离过近（< MIN_ITEM_SEC），不能留下 5 秒的条目
        self.assertTrue(all(i["end"] - i["start"] >= MIN_ITEM_SEC / 2 for i in items))

    def test_long_item_is_split(self) -> None:
        rows = [(0.0, 2.0, "Passage 1.")]
        t = 2.0
        while t < MAX_ITEM_SEC + 120:
            rows.append((t, t + 20.0, "A sentence of a very long monologue."))
            t += 20.0
            if int(t) % 60 == 0:
                t += 4.0
        items = build_items(lines(*rows))
        self.assertGreaterEqual(len(items), 2)
        self.assertTrue(all(i["end"] - i["start"] <= MAX_ITEM_SEC for i in items))


class EditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.items = build_items(lines(*REAL_CET6))

    def test_merge_with_next(self) -> None:
        merged = merge_with_next(self.items, 0)
        self.assertLess(len(merged), len(self.items))
        self.assertAlmostEqual(merged[0]["start"], 35.1, places=2)
        self.assertAlmostEqual(merged[0]["end"], 458.5, places=2)
        self.assertAlmostEqual(merged[0]["question_start"], 147.0, places=2)

    def test_split_item_at(self) -> None:
        split = split_item_at(self.items, 0, 100.0)
        assert split is not None
        self.assertEqual(len(split), len(self.items) + 1)
        self.assertAlmostEqual(split[0]["end"], 100.0, places=2)
        self.assertAlmostEqual(split[1]["start"], 100.0, places=2)
        self.assertIsNone(split[0]["question_start"])
        # 第二段 [100, 223] 保留了原来的题目段（147 起）
        self.assertAlmostEqual(split[1]["question_start"], 147.0, places=2)

    def test_split_outside_range_is_rejected(self) -> None:
        self.assertIsNone(split_item_at(self.items, 0, 10.0))
        self.assertIsNone(split_item_at(self.items, 0, 9999.0))

    def test_rename_and_delete(self) -> None:
        renamed = rename_item(self.items, 0, "校园对话")
        self.assertEqual(renamed[0]["label"], "校园对话")
        trimmed = delete_item(self.items, 0)
        self.assertEqual(len(trimmed), len(self.items) - 1)
        self.assertEqual([i["index"] for i in trimmed], list(range(1, len(trimmed) + 1)))

    def test_set_bounds_clamped(self) -> None:
        adjusted = set_start(self.items, 1, 10.0)  # 不能越过上一条的 end
        self.assertGreaterEqual(adjusted[1]["start"], adjusted[0]["end"])
        adjusted = set_end(self.items, 0, 9999.0)  # 不能越过下一条的 start
        self.assertLessEqual(adjusted[0]["end"], self.items[1]["start"])
        self.assertLess(adjusted[0]["start"], adjusted[0]["end"])

    def test_validate_catches_overlap_and_inversion(self) -> None:
        self.assertEqual(validate(self.items), [])
        broken = [dict(i) for i in self.items]
        broken[1]["start"] = broken[0]["end"] - 5.0
        self.assertTrue(validate(broken))
        inverted = [dict(i) for i in self.items]
        inverted[0]["end"] = inverted[0]["start"] - 1.0
        self.assertTrue(validate(inverted))


class ReviewRegressionTests(unittest.TestCase):
    def test_forced_split_keeps_items_in_time_order(self) -> None:
        # no cues and no gaps: the recursive max-length split must still emit
        # items sorted by start, otherwise the list reads out of order.
        rows = [(0.0, 12.0, "A continuous monologue without any pause at all.")]
        clock = 12.0
        while clock < 1400:
            rows.append((clock, clock + 12.0, "Another sentence of the same long monologue."))
            clock += 12.0
        items = build_items(lines(*rows))
        starts = [item["start"] for item in items]
        self.assertEqual(starts, sorted(starts))
        self.assertAlmostEqual(starts[0], 0.0, places=2)
        self.assertGreater(len(items), 3)

    def test_bare_kind_needs_to_be_the_whole_line(self) -> None:
        self.assertIsNone(cue_of("Interview went well, actually."))
        self.assertIsNone(cue_of("Story of my life."))
        self.assertIsNone(cue_of("Lectures are boring."))
        self.assertEqual(cue_of("Passage."), ("passage", "Passage"))
        self.assertEqual(cue_of("Conversation One"), ("conversation", "Conversation 1"))

    def test_trimming_end_past_questions_clears_the_block(self) -> None:
        items = build_items(lines(*REAL_CET6))
        trimmed = set_end(items, 0, 100.0)
        self.assertIsNone(trimmed[0]["question_start"])
        self.assertIsNone(trimmed[0]["question_end"])
        self.assertEqual(validate(trimmed), [])
        kept = set_end(items, 0, 200.0)
        self.assertAlmostEqual(kept[0]["question_start"], 147.0, places=2)

    def test_clamp_range_respects_duration(self) -> None:
        self.assertEqual(clamp_range(10.0, 500.0, 300.0), (10.0, 300.0))
        self.assertEqual(clamp_range(10.0, 12.0, None), (10.0, 12.0))
        start, end = clamp_range(300.0, 300.5, 300.0)
        self.assertLess(start, end)

    def test_segments_stale_detects_audio_and_model_change(self) -> None:
        doc = {"audio_sha1": "aaa", "engine": {"model": "small.en"}}
        self.assertIsNone(segments_stale(doc, "aaa", "small.en"))
        self.assertIn("音频", segments_stale(doc, "bbb", "small.en") or "")
        self.assertIn("small.en", segments_stale(doc, "aaa", "base.en") or "")
        self.assertIsNone(segments_stale(None, "aaa", "small.en"))


class SerializationTests(unittest.TestCase):
    def test_document_roundtrip(self) -> None:
        items = build_items(lines(*REAL_CET6))
        doc = build_document(
            paper_id="cet6-2024-06-1",
            audio="listening.mp3",
            audio_sha1="abc123",
            duration_sec=1620.5,
            engine={"name": "faster-whisper", "model": "small.en", "compute_type": "int8", "language": "en"},
            items=items,
        )
        self.assertEqual(doc["schema"], SCHEMA)
        self.assertEqual(doc["paper_id"], "cet6-2024-06-1")
        back = items_from_document(doc)
        self.assertEqual([i["label"] for i in back], [i["label"] for i in items])
        self.assertAlmostEqual(back[0]["question_start"], 147.0, places=2)

    def test_document_rejects_unknown_items(self) -> None:
        doc = build_document("p", "a.mp3", "x", 10.0, {"model": "m"}, [])
        self.assertEqual(items_from_document(doc), [])


class PlaybackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.item = build_items(lines(*REAL_CET6))[0]

    def test_range_excludes_questions_by_default(self) -> None:
        start, end = playback_range(self.item, include_questions=False)
        self.assertAlmostEqual(start, 35.1, places=2)
        self.assertAlmostEqual(end, 147.0, places=2)

    def test_range_includes_questions_when_asked(self) -> None:
        start, end = playback_range(self.item, include_questions=True)
        self.assertAlmostEqual(end, 223.0, places=2)

    def test_range_falls_back_to_full_item_without_questions(self) -> None:
        item = dict(self.item, question_start=None, question_end=None)
        self.assertEqual(playback_range(item, include_questions=False), (item["start"], item["end"]))

    def test_action_below_start_does_nothing(self) -> None:
        self.assertEqual(playback_action(10.0, 35.1, 147.0, loop=True), "none")

    def test_action_mid_range_does_nothing(self) -> None:
        self.assertEqual(playback_action(80.0, 35.1, 147.0, loop=False), "none")

    def test_action_at_end_loops_or_stops(self) -> None:
        self.assertEqual(playback_action(146.95, 35.1, 147.0, loop=True), "restart")
        self.assertEqual(playback_action(146.95, 35.1, 147.0, loop=False), "stop")


if __name__ == "__main__":
    unittest.main()
