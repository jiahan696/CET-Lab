# Changelog

All notable changes to this project are documented here.

## [1.4.1] - 2026-12-08

### Changed — 内置词库扩充至完整大纲规模

- **离线词库四级 1842 → 4031 词，六级 1350 → 2605 词**（合计约 6.6k 词条）：
  - 数据源：[ECDICT](https://github.com/skywind3000/ECDICT)（MIT）中带 `cet4`/`cet6`
    大纲标签的词条，取其音标/词性/中文释义字段；
  - 存量核心词库（sjzu-cet-express 同源 1842/1350）**原样保留**——词根词缀、
    主题、高频/中频/低频频级与既有排序全部不变，「高频词 1500」导出结果不变；
  - 新增大纲词频级标「大纲」，排序兜底在低频之后（不挤占高频榜），查词页
    徽标正常显示；六级新增词已做跨级去重（与四级重复者不重复添加）；
  - 词条内去重校验通过（大小写不敏感），释义内的多行/字面转义已压平。

## [1.4.0] - 2026-12-08

### Changed — AI 调用双通道：导入/解析/错题/评分弹选择框（TeleAgent vs 外部 AI）

- **通道选择框**（新 `channel.py`）：导入试卷、试卷解析、错题归纳、交卷
  评分（写作/翻译）四类调用统一先弹「选择处理方式」——
  - **TeleAgent 处理（推荐，随时可用）**：沿用原桥方式（落 pending 任务
    → 自动唤醒客户端 → 触发语预填剪贴板，引导粘贴发送），行为不变；
  - **外部配置 AI 处理**：exe 内置 AI 链路；**AI 未配置时选项置灰**
    （灰显 +「未配置」徽标 +「去配置 AI」按钮）。
- **导入链路改造**（`views/import_paper.py` + `pdf_import.py`）：
  - 删除"本地规则引擎优先"的默认导入路径（`build_imported_paper` 新增
    `use_rules` 参数，导入页固定传 `False`；模块与单测保留供 CLI 自检）；
  - 选 TeleAgent：`_import_via_teleagent` 立即落桥任务+唤醒+桥引导弹窗
    （含 done 轮询自动入库）；
  - 选外部 AI：走 pypdf 提取 + 视觉 OCR + `parse_cet_text` + AI 答案/
    解析/范文增强；**失败不再自动落桥**，提示改选 TeleAgent。
- **交卷评分改造**（`views/paper_exam.py`）：确认交卷且有主观题作答时
  弹通道框；TeleAgent=评分任务落桥（本轮暂计 0 分，写回自动合并），
  外部 AI=本机 15 分制评分（单题失败仍自动转桥兜底）；超时自动交卷
  保持自动模式（AI 可用→AI，否则直接落桥）；无主观题不弹框。
- **试卷解析/错题归纳改造**（`paper_exam.py` + `wrongbook.py` +
  新 `ai_notes.py`）：选外部 AI 时由本机 AI 直接生成 Markdown 报告，
  存入 `notes/`（与技能桥产物同构，报告页即时可读，`generated_by`=
  外部配置 AI）。

### Changed — 划词翻译改为鼠标附近小窗（仅外部 AI）

- `app.py`：选中文本后不再弹全屏 BottomSheet，改为 **overlay 浮层小窗**，
  `Win32 GetCursorPos + ScreenToClient + GetDpiForWindow` 取鼠标逻辑坐标
  定位（边缘自动夹取，非 Windows/探测失败退回窗口中部）；AI 未配置在小窗
  内给出「去配置 AI」入口；翻译失败小窗内报错；60 秒无操作自动关闭。
  （已实测 Flet 1.0.5 `page.overlay` + `Container(left/top)` 绝对定位生效。）

### Added — 查词（学习页第四段）+ 词库导出

- **内置四六级词库**（新 `cetapp/vocab.py` + `assets/vocab/*.csv`）：
  CET4 1842 词 / CET6 1350 词（含音标/词性/释义/词根词缀/主题/频级），
  全离线；CSV 与 sjzu-cet-express 技能同源。
- **查词分段**（新 `views/dictionary.py`，学习页新增「查词」）：
  前缀联想搜索 → 词条卡（频级/级别徽标、释义、词根、主题）→ 加入单词本；
  「AI 例句与派生词」（新 `ai_agent.word_details`，中英例句+派生词族）；
  AI 未配置时按钮置灰并引导设置。
- **词库导出**（单词本页「词库导出」菜单）：导出所有四级/六级单词
  （1842/1350）、四级高频词 1500、六级高频词 1500（高频优先取足 1500，
  六级全量 1350）；UTF-8-BOM CSV → `<数据目录>/exports/`，导出后自动打开。

### Fixed

- Flet 1.0.5 兼容：`PopupMenuItem` 需用 `content=`（不支持 `child`/`text`）。

## [1.3.0] - 2026-12-08

### Added — 设置系统 / 回收站 / PDF 导出 / 苹果风重设计（功能零删改）

- **设计系统重构（Apple 简约风）**：`theme.py` 重写为「活令牌」架构 ——
  令牌运行时可换，`apply()` 把新色板同步写回所有已加载视图模块，
  换肤即时生效、无需重启。浅色/深色双中性色板 × 6 组强调色；
  纯色面 + hairline 分割 + iOS 系统色的新组件外观（按钮/导航/卡片/
  分段控件全部重绘），窗口标题栏跟随明暗。
- **设置系统（新页面）**：外观模式（浅色/深色）、强调色（苹果蓝/青/
  靛/粉/橙/石墨）、字体族、全局字号（紧凑/标准/大/特大，通过对
  Text/TextField/Dropdown 的轻量构造补丁实现）、面板强度；
  回收站开关；AI 设置入口；数据目录直达；关于与隐私说明。全部
  偏好保存在本地 user_data.json。
- **回收站**：错题 / 单词 / 导入试卷 / 学习报告的删除改为初步删除 ——
  条目进入 `recycle_bin.json`（试卷文件原地保留仅从列表隐藏；报告文件
  移入 `recycle_notes/`），设置页可逐条恢复、彻底删除或一键清空；
  彻底删除时才物理删除文件。设置中关闭回收站即回到 v1.2.x 直接删除
  行为。
- **PDF 导出（零联网）**：错题本（含题目/选项/答案对照/解析）、单词本
  （词条卡）、学习报告（Markdown 转排：标题/表格/列表/引用）三类本地
  导出；reportlab + Windows 系统中文字体内嵌，输出到 `exports/` 并自动
  打开。
- **导航合并**：刷题 + 单词 + 错题 → 「学习」（iOS 分段控件切换，三路由
  照常直达）；报告 + 成绩 → 「报告」；独立 AI 入口并入「设置」。顶栏
  从 8 项收敛为 5 项。旧路由全部保留兼容（首页快捷卡、外部跳转不受影响）。

### Compatibility

- 所有旧功能（模考/刷题/精听/导入桥/评分桥/报告桥/错题重做/AI 划词）行为
  保持不变；`paper_questions`、Store API 与既有数据格式完全兼容。

## [1.2.6] - 2026-12-08

### Changed — 听力识别彻底去联网（唯一内置模型，恢复"开箱即用"）

- **删除全部模型下载代码**：`listening_media.py` 不再包含任何网络路径
  （urllib 下载/重试/hf-mirror 端点整体移除，约 75 行）。识别模型只有
  faster-whisper-base.en 一个，随安装包内置（Setup 装入 `{app}\models\`，
  dist 免安装版同目录自带 `models\`）；解析顺序 = 本机缓存 → 内置副本，
  两者皆缺直接报错提示重装——**任何情况下都不可能发起或弹出下载**。
- **移除 small.en 可选模型**：历史设置里残留的 small.en 自动回退为
  base.en；模型下拉仅剩 base.en（内置）。「开始分析」不再出现下载确认框。
- **兼容旧缓存标记**：早期预置缓存写入的 `{"model_bin": ...}` 标记重新
  视为有效。此前新格式校验把这类缓存误判为"不存在"，即使模型完好也会弹
  出"需要先下载识别模型"确认框——这正是"明明内置了还要求下载"的根因，
  本版同时修复了这条路径。
- 切分/转写/精听训练流程与既有实现完全一致，仅模型获取方式改为纯本地。

## [1.2.5] - 2026-12-07

### Changed

- **ASR model bundled with the installer (restore "works out of the box")**:
  the listening drill previously required a one-time model download
  (default `small.en`, ~461 MB from hf-mirror) before the first analysis;
  on machines where the download kept failing the drill was unusable.
  - The Setup installer now ships `faster-whisper-base.en` (139 MB) into
    `{app}\models\faster-whisper-base.en\`; the model resolution order is
    app-data cache → bundled copy → (legacy) download fallback, so a fresh
    install transcribes immediately with zero network access.
  - `DEFAULT_MODEL` switched from `small.en` to `base.en`; the model picker
    keeps `small.en` as an explicit opt-in (download dialog only appears for
    non-bundled models).
  - `listening_media.py` gains `bundled_model_dir()` / `bundled_files_ok()` /
    `model_available()`; `analyze_audio` reports whether the bundled copy was
    used; UI wording updated ("已就绪（内置）").

## [1.2.4] - 2026-12-07

### Changed

- **Event-driven bridge wake-up (replaces scheduled-task polling)**: the previous
  design relied on a TeleAgent cron job scanning `ai_bridge/pending` every 5
  minutes — slow (up to 5 min latency), always-on, and out of the user's
  control. Bridges are now event-driven at the moment a task is written:
  - New `wake_teleagent()` in `cetapp/skill_bridge.py`: copies the trigger
    phrase for that bridge kind into the clipboard (pure-ctypes
    `CF_UNICODETEXT`, zero dependencies) and brings TeleAgent to the front via
    the official deep link `teleai-cowork://open` (falls back to the existing
    exe launch when the protocol is unavailable).
  - All four task-creation sites now wake TeleAgent automatically: import
    fallback (parse), submit without AI / AI failure (score), paper analysis
    and wrong-question summary (note).
  - Users switch to the TeleAgent window and press Ctrl+V + Enter (the phrase
    is already copied) — or just say it — and the single-run processing starts
    immediately; no 5-minute wait, nothing running in the background.
  - Import/notes score dialogs updated to the new wording; the trigger phrase
    is also embedded in the bridge task payload (`trigger` field).
  - Result side is unchanged: the existing 30s done-watchers keep merging
    scores/papers/notes automatically once TeleAgent writes them back.

## [1.2.3] - 2026-12-07

### Changed

- **Fully automatic bridge ("zero manual steps")**: every TeleAgent bridge
  flow is now automatic end to end — no trigger phrases, no manual merges.
  - **Score bridge**: after a paper submit that falls back to the bridge,
    the app polls the done directory every 30s; once TeleAgent writes the
    scores back they are merged into the record automatically and the
    result page refreshes in place (or a toast points to "历史成绩" if the
    user navigated away). The "合并 TeleAgent 评分" button remains as a
    manual fallback.
  - **Import bridge**: the fallback dialog now reads "已转交 TeleAgent
    （自动处理中）", polls done every 30s, auto-merges the parsed paper
    into the library, closes itself and jumps to the exam page.
  - **Note bridge (试卷解析 / 错题归纳)**: prompts now say tasks are queued
    and generated automatically; the reports page already reads new
    reports live on open.
- All bridge copy updated to automatic semantics (no more "在 TeleAgent
  中说…").

## [1.2.2] - 2026-12-07

### Fixed

- **Import hang on scanned PDFs**: the legacy re-parse path could spin for a
  very long time on garbled text extracted from scanned papers (progress stuck
  around 45% with no way out). When the rules engine fails and no AI gateway
  is configured, the import now raises immediately and hands over to the
  TeleAgent bridge instead of re-parsing the same text a second time.
- **Bounded work**: the rules-engine call (extract + structural parse) now
  runs in a worker thread with a 90s bound, and the legacy parser with a 60s
  bound — the dialog can never hang forever.

### Added

- **TeleAgent client integration ("exe knows where the agent is")**:
  `find_teleagent()` / `launch_teleagent()` in `cetapp/skill_bridge.py`
  detect the TeleAgent desktop client (user override via
  `<data_dir>/agent_path.json` → common install roots → registry uninstall
  entries). After a failed import falls back to the bridge, a dialog with an
  "打开 TeleAgent" button opens or focuses the client, with step-by-step
  instructions ("处理四六级导入任务"). No polling, no background service —
  purely user-triggered.

## [1.2.1] - 2026-12-07

### Fixed

- **Import bridge crash**: `ImportPaperView` referenced a non-existent
  `self.store` attribute while writing the TeleAgent parse task after a failed
  import, so the fallback path itself raised
  `'ImportPaperView' object has no attribute 'store'` and the user only saw
  "桥接任务创建失败". The view now exposes `store` like every other view
  (regression tests in `tests/test_import_bridge.py`).
- **Import fallback scope**: any failed import (with or without a configured
  AI gateway) now falls back to the TeleAgent parse bridge, so scanned or
  exotic PDFs always have a recovery path instead of a dead end.
- **Scoring fallback**: when the in-app AI is configured but a writing or
  translation scoring call fails, the exam view now writes a TeleAgent score
  task so subjective scores can still be merged later (previously only the
  "AI not configured" path did).
- **BOM robustness**: all bridge/paper/config JSON reads switched to
  `utf-8-sig` on both sides (CET-Lab `cetapp` and the skill's bridge scripts),
  so files saved by Windows editors/tools with a UTF-8 BOM no longer fail or
  get silently skipped.

## [1.2.0] - 2026-12-07

### Added

- **TeleAgent import bridge** (`ai_bridge/pending|done`, kind=parse): when the
  rules engine cannot parse a paper and no AI gateway is configured (scanned or
  non-standard PDFs), the import dialog writes a bridge task with the PDF/audio
  paths; the `sjzu-cet-express` skill parses it (rules engine, or TeleAgent
  reads the PDF page by page for scans) and writes back a
  `cet-glass-paper/v1` paper; papers auto-merge into the library on app start
  or when re-entering the import page. Paper import is now fully usable
  without any API key.
- `list_pending_tasks(kind=...)` and `write_parse_task` /
  `merge_done_papers` / `merge_pending_done` in `cetapp/skill_bridge.py`;
  startup merge now handles both scoring and parsed papers.
- Unit tests for the parse bridge (task round-trip, library merge, bad
  payload archiving).
- **TeleAgent report bridge (报告中心)** (`cetapp/notes.py`, `views/notes.py`):
  a new "报告" page renders Markdown study reports written by the
  `sjzu-cet-express` skill into `notes/<id>.json` (`cet-teleagent-note/v1`).
  The wrongbook gains a "错题归纳" button and each paper card a "解析" button;
  both write self-contained `ai_bridge/pending/` note tasks (kind=note,
  note_type=analysis|error) that TeleAgent turns into reports via the skill's
  new `bridge_note.py` (local word-frequency / long-sentence / wrong-item
  draft stats, then curated Markdown), readable in-app via the report center
  with live refresh — no merge, no restart, no network. `write_note_task` /
  `pending_note_tasks` added to `cetapp/skill_bridge.py`; unit tests included.

## [1.1.0] - 2026-12-06

### Added

- **Rules-engine import pipeline** (`cetapp/rules_engine.py`, ported from the
  `sjzu-cet-express` skill engine): three-tier PDF text extraction
  (pdftotext `-layout` → PyMuPDF optional → pypdf), structural parsing with
  precise gaps (question number + line number, never guessed), KEYS grid
  sampling verification, passage splitting, and a converter into
  `cet-glass-paper/v1`. Import now prefers this local, zero-AI, seconds-fast
  path; the previous pypdf+AI pipeline remains as automatic fallback when gaps
  are non-empty (behavior preserved).
- **TeleAgent data bridge** (`cetapp/skill_bridge.py`): when AI is not
  configured, submitting an exam writes a pending writing/translation scoring
  task to `ai_bridge/pending/`. The `sjzu-cet-express` skill (TeleAgent) scores
  it against the CET 15-point rubric and writes `ai_bridge/done/`; scores are
  merged back into history on app startup or via the "合并 TeleAgent 评分"
  button on the result page.
- Skill-side paper import interop: the skill can drop parsed
  `cet-glass-paper/v1` papers directly into `data/papers/<id>/paper.json`;
  the paper library picks them up on reload.
- CLI self-check entry: `python -m cetapp.rules_engine --paper <pdf|txt>`.
- Unit tests for the rules engine (structure, gaps, no-listening policy,
  converter round-trip scoring) and the TeleAgent bridge.

### Changed

- Import progress messages now distinguish 本地规则引擎解析 from AI 解析/视觉识别.
- Import metadata records the used engine (`rules` / `legacy`) and any gaps.

## [1.0.0] - 2026-11-01

### Added

- Liquid-glass Flet UI with responsive desktop/mobile navigation.
- Full mock exam flow: writing, listening audio, split-pane reading, translation.
- Absolute deadline countdown, autosave/resume, auto-submit, and history.
- AI selection translation with a persistent wordbook.
- AI writing/translation scoring (CET 15-point scale → 106.5).
- PDF + answer PDF + audio import with local parsing and optional AI vision OCR.
- Fixed `cet-glass-paper/v1` template and import documentation.
- 45 self-authored practice questions, wrongbook, wordbook, history charts.
- Windows DWM titlebar fix for visible caption buttons.
- Support for papers without a listening section.
- Unit tests for scoring, persistence, timer, paper schema, AI fallback, and wordbook.

### Changed

- Reading banks moved to the top of the right question pane.
- Section B hints show a complete first sentence (full paragraph on hover).
- Reading passages are reflowed into paragraphs with first-line indentation.
- Word bank uses readable cards instead of a single small text block.

### Security / distribution

- No API key is included in the repository.
- Official CET PDFs, answer PDFs, and listening audio are intentionally excluded.
- Runtime data, imported papers, build artifacts, and local screenshots are gitignored.

> AI生成
