# Listening Segment Drill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 CET Glass Lab 加一个独立的「精听」小工具：把一套试卷的听力音频切成 Conversation 1 / Passage 1 / Recording 1… 条目，每条可单独循环播放（带文本、可编辑边界），结果缓存在试卷目录。

**Architecture:** 纯函数切分层（`listening_split`，无 IO 无模型）→ 媒体层（`listening_media`：模型下载、PyAV 解码、faster-whisper 转写）→ 后台任务层（`listening_jobs`，线程 + 进度/取消）→ 视图层（`views/listen_drill.py`）。模型外置在数据目录，exe 不打包模型。与模考流程零耦合。

**Tech Stack:** Python 3.14 / Flet 1.0.5 / faster-whisper 1.2.1 + ctranslate2 4.9.2 (int8, CPU) / PyAV 19（只用来解码，`faster_whisper.audio.decode_audio` 与 av19 不兼容，必须绕开）/ unittest。

**Spec:** `docs/superpowers/specs/2026-12-06-listening-segment-design.md`

## Global Constraints

- Python `>=3.10`（本机 3.14.7），不引入 torch。
- 模型不打包进 exe；默认 `small.en`（`model.bin` 483,545,366 B），可选 `base.en`（145,216,508 B）。
- 模型/音频下载只走 `https://hf-mirror.com`，可用 `CET_ASR_ENDPOINT` 覆盖。
- 音频解码必须用 PyAV 自带 API（`av.open` 不带 `metadata_errors`），把 16k 单声道 float32 ndarray 传给 `model.transcribe`。
- 所有新增持久化 JSON 用 `utf-8` + `atomic replace`（沿用 `store._atomic_write` 的思路，临时文件 + `os.replace`）。
- 现有 17 个测试必须继续全绿；`python -m unittest discover -s tests` 为唯一测试入口。
- 不修改 `paper_exam.py`，不在模考页加入口。
- 新增导航项必须支持 `compact`（窄屏收图标）。

## Review Focus

- **音频没有旁白**（纯对话、或用户截取的一段）：必须退化为静音间隙切分，不能产出 0 条目或 1 条 27 分钟的条目。
- **转写丢/合并句子**（真实音频里 801.8–864.5 一段把整段 Section C 说明合成一句）：不能因此把条目边界放到说明段里，也不能把两个条目粘成一个。
- **`end` 恰好等于音频时长**：最后一条播放到结尾不能卡在循环里反复触发 seek。
- **手动编辑制造重叠/倒置**：起点 ≥ 终点、和相邻条目交叉时必须被 `validate` 拦下，不能静默写盘。
- **没有音频的试卷 / 音频文件被删**：工具页给出空态而不是抛异常。
- **取消/失败后重进页面**：不能残留「进行中」状态挡住重新分析。

---

### Task 1: 切分核心（cue 识别 + 建条目）

**Files:**
- Create: `cetapp/listening_split.py`
- Test: `tests/test_listening_split.py`

**Interfaces:**
- Produces:
  - `SCHEMA = "cet-glass-listening/v1"`，`MIN_ITEM_SEC = 20.0`，`GAP_SEC = 2.0`，`MAX_ITEM_SEC = 420.0`
  - `cue_of(text: str) -> tuple[str, str] | None` — 返回 `(kind, label)`；`kind ∈ {"conversation","passage","recording","lecture","dialogue","talk","interview","report"}`，`label` 形如 `"Conversation 1"`
  - `is_question_cue(text: str) -> bool`
  - `classify_role(text: str) -> str` — `"narration" | "question" | "speech"`
  - `normalize_lines(raw: list[dict]) -> list[dict]` — 输入/输出都是 `{"start": float, "end": float, "text": str, "role": str}`
  - `build_items(lines: list[dict]) -> list[dict]` — 每条 `{"id","index","label","kind","start","end","question_start","question_end","source","lines"}`

- [ ] **Step 1: Write the failing tests**

```python
def test_cue_of_recognises_real_announcements():
    assert cue_of("Conversation 1") == ("conversation", "Conversation 1")
    assert cue_of("Conversation One") == ("conversation", "Conversation 1")
    assert cue_of("Passage 2. Believe it or not") == ("passage", "Passage 2")
    assert cue_of("Recording 3.") == ("recording", "Recording 3")
    assert cue_of("In this section you will hear two long conversations.") is None

def test_build_items_matches_real_cet6_shape():
    segs = [
        (0.8, 9.2, "College English Test Band 6 Part 2 Listening Comprehension Section A Directions."),
        (9.2, 35.1, "In this section you will hear two long conversations."),
        (35.1, 37.2, "Conversation 1"),
        (37.2, 147.0, "Thank you for meeting with me, Stephen."),
        (147.0, 151.9, "Questions 1-4 are based on the conversation you have just heard."),
        (151.9, 223.0, "Question 1. What does the woman say she will do?"),
        (223.0, 225.0, "Conversation 2"),
        (225.0, 342.9, "Next, we have a special science-related news story."),
        (342.9, 427.1, "Questions 5 to 8 are based on the conversation you have just heard."),
        (427.1, 458.5, "Section B Directions. In this section you will hear two passages."),
        (458.5, 460.5, "Passage 1."),
        (460.5, 594.9, "Dietary guidelines form the basis for nutrition advice."),
    ]
    items = build_items(normalize_lines([{"start": s, "end": e, "text": t} for s, e, t in segs]))
    assert [i["label"] for i in items] == ["Conversation 1", "Conversation 2", "Passage 1"]
    assert items[0]["start"] == 35.1 and items[0]["end"] == 223.0
    assert items[0]["question_start"] == 147.0 and items[0]["question_end"] == 223.0
    assert items[1]["question_start"] == 342.9
    assert items[2]["start"] == 458.5
    assert all(i["source"] == "auto" for i in items)

def test_no_cues_falls_back_to_gap_split():
    lines = normalize_lines([...])  # 5 句，间隔 3 秒，总长 300 秒
    items = build_items(lines)
    assert len(items) >= 2

def test_short_tail_is_merged_and_long_item_split(): ...
def test_directions_only_audio_yields_no_items(): ...
```

- [ ] **Step 2: Run tests, expect ImportError**

Run: `CET-Lab\.venv\Scripts\python.exe -m unittest tests.test_listening_split -v`

- [ ] **Step 3: Implement `cetapp/listening_split.py`**

要点：`_WORD_INDEX` 把 `one…ten` 映射成数字；cue 正则大小写无关、允许句尾标点；`build_items` 先收集 cue 位置，再两两成段，最后套 `MIN_ITEM_SEC` / `MAX_ITEM_SEC` 修正并 `reindex`。

- [ ] **Step 4: Run tests until green**

- [ ] **Step 5: Commit** `feat: split listening audio into cue-anchored items`

---

### Task 2: 编辑操作 + 文档序列化 + 播放区间

**Files:**
- Modify: `cetapp/listening_split.py`
- Test: `tests/test_listening_split.py`

**Interfaces:**
- Produces:
  - `merge_with_next(items, index) -> list[dict]`（合并后 `question_start` 取前者，`end` 取后者）
  - `split_item_at(items, index, at: float) -> list[dict] | None`（`at` 不在区间内返回 `None`）
  - `rename_item(items, index, label) -> list[dict]`
  - `delete_item(items, index) -> list[dict]`
  - `set_start(items, index, at) / set_end(items, index, at)`（自动夹在相邻条目之间）
  - `validate(items) -> list[str]`（空列表 = 合法）
  - `build_document(paper_id, audio, audio_sha1, duration_sec, engine, items) -> dict`
  - `items_from_document(doc) -> list[dict]`
  - `playback_range(item, include_questions: bool) -> tuple[float, float]`
  - `playback_action(position: float, start: float, end: float, loop: bool) -> str` — `"none" | "restart" | "stop"`

- [ ] **Step 1: Write failing tests**（merge/split/rename/delete/validate/roundtrip/playback_action 各一）
- [ ] **Step 2: Run, expect failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run tests**
- [ ] **Step 5: Commit** `feat: editable listening items and playback ranges`

---

### Task 3: 媒体层（模型下载 / 解码 / 转写）

**Files:**
- Create: `cetapp/listening_media.py`
- Test: `tests/test_listening_media.py`

**Interfaces:**
- Produces:
  - `MODELS: dict[str, dict]`，`DEFAULT_MODEL = "small.en"`，`MODEL_FILES = ("config.json","model.bin","tokenizer.json","vocabulary.txt")`
  - `model_dir(name: str, data_dir: Path | None = None) -> Path`
  - `model_ready(name: str, data_dir=None) -> bool`（四个文件齐全且 `.complete` 内容大小匹配）
  - `ensure_model(name, *, data_dir=None, endpoint=None, on_progress=None, cancel=None) -> Path`
  - `sha1_file(path: Path) -> str`
  - `decode_pcm(path: Path) -> Any`（16k 单声道 float32 ndarray）
  - `transcribe_segments(pcm, model_path: Path, *, language="en", on_progress=None, cancel=None) -> list[dict]`

- [ ] **Step 1: Tests（不联网）**：`model_dir` 路径含模型名；`model_ready` 对空目录为 False；写入四个空文件 + `.complete` 后为 True；`sha1_file` 对固定内容的临时文件等于已知值；`ensure_model` 在 `cancel` 已置位时抛 `ModelError("cancelled")`。
- [ ] **Step 2–4: 实现并跑绿**
- [ ] **Step 5: Commit** `feat: whisper model download and pcm decode`

---

### Task 4: 试卷目录读写 + 后台任务

**Files:**
- Modify: `cetapp/paperlib.py`（`segments_path` / `load_segments` / `save_segments` / `papers_with_audio`）
- Create: `cetapp/listening_jobs.py`
- Modify: `cetapp/store.py`（`asr_model()` / `set_asr_model()`，默认 `"small.en"`）
- Test: `tests/test_listening_jobs.py`

**Interfaces:**
- Produces: `PaperLibrary.segments_path(paper) -> Path | None`、`load_segments(paper) -> dict | None`、`save_segments(paper, doc) -> Path`、`papers_with_audio() -> list[dict]`
- Produces: `class ListeningJob`（字段 `paper_id/state/progress/error/document`，`state ∈ {"running","done","error","cancelled"}`，`cancel()`）、`class ListeningService`（`start(paper, audio_path, model_name, transcriber=None) -> ListeningJob`、`job(paper_id)`、`cancel(paper_id)`）
- 测试注入假 transcriber（不碰模型）：`transcriber=lambda pcm, **kw: [{"start":0,"end":1,"text":"Conversation 1"}]`

- [ ] **Step 1: Tests**：保存后 `load_segments` 拿回同一 dict；`segments_path` 对内置试卷返回 `None`；服务跑完后 `state == "done"` 且 `document.items` 非空；转写抛异常 → `state == "error"` 且 `error` 含消息；取消 → `state == "cancelled"`。
- [ ] **Step 2–4: 实现并跑绿**
- [ ] **Step 5: Commit** `feat: paper-level segment cache and background analysis job`

---

### Task 5: 精听视图 + 导航

**Files:**
- Create: `cetapp/views/listen_drill.py`
- Modify: `cetapp/app.py`（`navigate` 加 `drill` 分支、导航项、「精听」入口、保活 `ListeningService`）
- Test: 手动 UI 冒烟（无自动化，Flet 视图不进 unittest）

**Interfaces:**
- Consumes: Task 1–4 的全部接口。
- Produces: `class ListenDrillView`（`build() -> ft.Control`，`full_screen = False`）

- [ ] **Step 1: 视图骨架**：试卷下拉（`papers_with_audio`）、状态 pill、`开始分析` / `重新分析` / `手动切分`、空态。
- [ ] **Step 2: 分析流程**：确认框（模型体积）→ `service.start` → 每 250ms 轮询进度条 → 完成写 `save_segments` 并重绘。
- [ ] **Step 3: 条目列表 + 播放**：卡片列表、`▶ 精听`、播放条（范围进度、循环、倍速、含题目开关、上/下一条）。
- [ ] **Step 4: 编辑**：设为起点/终点、合并、拆分、改名、删除；每次改动 `validate` 后 `save_segments`。
- [ ] **Step 5: 导航接入** 并手动跑 `flet run main.py` 冒烟。
- [ ] **Step 6: Commit** `feat: listening drill page`

---

### Task 6: 打包与文档

**Files:**
- Modify: `requirements.txt`、`pyproject.toml`、`build.ps1`、`README.md`、`.gitignore`
- Test: 构建 + 启动

- [ ] **Step 1:** `requirements.txt` 增 `faster-whisper==1.2.1`、`ctranslate2==4.9.2`、`av==19.0.2`；`pyproject.toml` 同步；`.gitignore` 加 `data/models/`。
- [ ] **Step 2:** `build.ps1` 增 `--hidden-import` / `--collect-binaries ctranslate2` / `--collect-all faster_whisper` / `--collect-all av`。
- [ ] **Step 3:** 跑 `build.ps1`，记录 exe 大小；双击启动，进「精听」页。
- [ ] **Step 4:** README 补「精听」一节（模型下载、离线用法、手动切分）。
- [ ] **Step 5: Commit** `build: bundle faster-whisper and document listening drill`

---

### Task 7: 真实音频端到端验证

**Files:**
- Create: `tools/check_split.py`（开发用：对本地音频跑分析并打印条目，不入 UI）
- Test: 用 `E:\windows\下载\cet6_2024_06_1.mp3`

- [ ] **Step 1:** 跑 `tools/check_split.py`，确认 7 条（2 对话 + 2 短文 + 3 录音），边界对照实测表（35.1 / 223.0 / 458.5 / 654.4 / 881.8 / 1118.0 / 1358.9）。
- [ ] **Step 2:** 记录 `small.en` 的实际耗时与内存；若 > 5 分钟，把默认模型改为 `base.en` 并改 README。
- [ ] **Step 3:** 全量测试 + 构建 + 提交。
