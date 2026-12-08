# 听力按对话切割 + 单条精听 · 设计

日期：2026-12-06
状态：待批准

## 背景与意图

现在「模考」里的听力是**一整个音频文件**（`papers/<id>/listening.mp3`），进入听力 section 就从头播到尾、播放期间不可暂停。用户想复习时只想反复听某一个对话，做不到——只能自己拖进度条，而且不知道哪个对话在哪一段。

本次要加的能力：**把一段听力音频切成若干条目（Conversation 1 / Passage 1 …），每条可以单独循环精听**，切错了能手动修。

定位上它是一个**独立小工具**，和错题本、单词本同级：顶部导航一个入口，自己选试卷、自己切、自己听。**不进仿真模考流程**，不参与计时/交卷/评分。

用户明确放弃「男声/女声区分」和「轮次级拆分」，只做**条目级**。

## 目标

1. 对一套带音频的导入试卷，一键把整段听力切成条目，每个条目有 `start` / `end` / 名称 / 类型 / 文本。
2. 点条目只播放该条目的时间区间，支持循环、倍速、上一条/下一条。
3. 自动切分结果可编辑：改边界、合并、拆分、改名、删除，改完持久化。
4. 分析结果缓存在试卷目录，下次直接读，不重复跑模型。
5. 没有模型 / 没网 / 模型下载失败时，仍能**手动打点**建条目（这就是「C 兜底」）。
6. 打包出的 exe 能跑，模型不进 exe。

## 非目标

- 不做说话人分离、不做男女声判定、不做轮次级切分（用户已排除）。
- 不做音频文件本身的剪切/转码；「精听某条」是**播放区间**，不是生成新音频文件。
- 不做实时流式转写、不做云端 ASR。
- 不改模考流程的「听力不可暂停」规则；精听是独立学习模式。
- **不在模考页加任何入口或按钮**，不在 `paper_exam.py` 里调用精听逻辑；两套代码只通过磁盘上的 `listening_segments.json` 发生关系（而且模考页根本不读它）。
- 不自动把条目和题目号对齐（Section A 的 8 道题归到哪个对话）——留到以后。

## 反目标（技术上能做出但会算失败）

- 把 484MB 模型打进 exe，让 exe 变成 500MB+：不行，模型必须外置下载。
- 分析时卡住整个 UI：不行，必须后台跑 + 进度 + 可取消。
- 自动切分「差不多能听」但边界偏 30 秒以上：不行，误差目标 ≤ 3 秒，且必须能手动修。
- 没有模型就整个功能不可用：不行，手动打点必须独立可用。

## 约束

- Python 3.14.7，Windows 11，纯 CPU，无 GPU。
- `github.com` / `huggingface.co` 直连超时；`hf-mirror.com` 可用（已验证 `model.bin` 返回 200：small.en 483,545,366 B，base.en 145,216,508 B）。
- pyannote 的说话人模型在 HF 上是 gated，国内镜像拿不到 → 不用（本来也不要了）。
- 现有试卷 JSON **没有**任何对话结构，边界只能从音频算。
- 现有 exe 66MB；精听功能预计让它涨到 150–250MB。
- 必须守住现有测试（17 个）全绿。

## 方案比较

**A. ASR 自动切分（faster-whisper，选中）**
转写整段音频拿句子时间戳，用「旁白提示语 + 长静音间隙」切条目，顺带产出全文稿。
优点：CET 音频里 `Conversation One` / `Questions 1 to 4 are based on…` 这类旁白是强信号，切点准；有文本才能做「点句子跳转」。
代价：首次下载模型、CPU 上跑几分钟、exe 涨约 100–180MB。

**B. 纯静音切分（落选）**
ffmpeg 解码 + 能量/webrtcvad 找长停顿。极轻，但对话内部的长停顿会被误切，旁白和正文之间往往停顿很短，条目也没法命名。只作为最后兜底，不单独做 UI。

**C. 手动打点（选中，作为兜底）**
播放时「设为起点 / 设为终点」建条目。零依赖、100% 准确，和 A 共用同一份 JSON 与同一套编辑操作。

**结论：A 为主 + C 兜底，共用一套数据格式和编辑 UI。** B 不实现。

## 数据格式

存到试卷目录：`papers/<paper_id>/listening_segments.json`（和 `paper.json`、`listening.mp3` 同级，整个文件夹可以直接复制走）。

```json
{
  "schema": "cet-glass-listening/v1",
  "paper_id": "2025-12-cet4-set1",
  "audio": "listening.mp3",
  "audio_sha1": "9f2c…",
  "duration_sec": 1580.4,
  "engine": {"name": "faster-whisper", "model": "small.en", "compute_type": "int8", "language": "en"},
  "created_at": "2026-12-06T15:00:00+08:00",
  "edited_at": null,
  "edited": false,
  "items": [
    {
      "id": "itm-1",
      "label": "Conversation 1",
      "kind": "conversation",
      "start": 35.1,
      "end": 223.0,
      "question_start": 147.0,
      "question_end": 223.0,
      "source": "auto",
      "lines": [
        {"start": 12.4, "end": 15.1, "text": "Conversation One", "role": "narration"},
        {"start": 15.1, "end": 19.8, "text": "Good morning, I'd like to ask about…", "role": "speech"}
      ]
    }
  ]
}
```

- `kind` ∈ `conversation` / `passage` / `lecture` / `news` / `interview` / `unknown`。
- `role` ∈ `narration`（旁白、题目说明）/ `question`（`Question 1.` 这类题目朗读）/ `speech`。
- `items` 是唯一事实来源；`edited: true` 表示用户动过，重新分析前要二次确认。
- 缓存失效条件：`audio_sha1` 变了，或 `engine.model` 和当前选的模型不一致 → 提示「需重新分析」（不自动覆盖 `edited: true` 的结果）。

## 切分算法（纯函数，不依赖 flet / 模型）

输入 whisper segments（`start` / `end` / `text` 列表），输出 items。

**2026-12-06 用真实真题（CET6 2024-06 第一套，1620 秒）实测后的定稿：**

- 真实音频的旁白是 `Conversation 1`、`Conversation 2`、`Passage 1`、`Passage 2`、`Recording 1`、`Recording 2`、`Recording 3`，每段正文后跟 `Questions 1-4 are based on the conversation you have just heard.` + 逐题朗读。
- 每个条目的自然区间是 **「旁白句起点 → 下一段旁白起点」**，包含它后面的题目朗读。
- 专听时用户想听的是**正文**，不想每次循环都听 4 道题 → 条目内再切出 `question_start`（`Questions X-Y are based on…` 那句的起点）和 `question_end`（= 条目 `end`）。**默认只播正文**，可切换「含题目」。
- 开场的 `Section A, Directions…` 大段说明、以及中间的 Section B/C 说明**不单独成条目**（但第一个条目的 `start` 从 `Conversation 1` 旁白起）。
- 收尾的 `That's the end of listening comprehension.` 不单独成条目。

算法：

1. 规范化：去首尾空白与 `>>` 标记，丢掉纯标点句子。
2. 找出所有 **cue 行**：句子开头命中下列模式（大小写无关）→ 记为候选项起点。
   - `^(section [a-c]\b|part (one|two|three|i{1,3}|iv)\b)` —— 说明段，只作为「上一段结束」的信号，不建条目
   - `^(conversation|dialogue|passage|lecture|talk|recording|report|news report|interview|story)\s*\d*\b` —— 建条目
   - `^questions? \d+\s*(-|to|through|and)\s*\d+` —— 题目段起点（写进上一个条目的 `question_start`）
3. 相邻两个「建条目」cue 之间就是一个条目。若第一个条目之前有音频（说明段）→ 丢弃（不进 items）。
4. **静音兜底**：一个建条目 cue 都没识别到时，用间隙切：相邻句子间隔 ≥ `GAP_SEC`(2.0s) 且当前条目已 ≥ `MIN_ITEM_SEC`(20s) → 切。
5. **长度约束**：超过 `MAX_ITEM_SEC`(420s) 的条目在内部最大间隙处强制再切；短于 `MIN_ITEM_SEC` 的条目并入相邻条目。
6. **命名**：`kind` 由 cue 词推断（conversation / passage / recording / lecture / …）；`label` 用 cue 的原始文字规范化成标题（`Conversation 1`、`Passage 2`、`Recording 3`）；无 cue 时 `第 N 段` / `kind=unknown`。
7. **幂等**：同一输入必然同一输出（顺序、编号稳定），便于测试与缓存比对。

`question_start` 找不到时（音频没读出题目说明）就留 `null`，此时「正文」= 整个条目。

## 实测基线（写进验收）

- 机器：本机（Windows 11，CPU，`int8`）。CET6 一套 1620 秒听力：`base.en` 转写 **30.7 秒**（约 53× 实时），解码 1.8 秒。据此 `small.en` 预计 1.5–2.5 分钟，远好于 8 分钟预算 → **默认用 `small.en`**。
- `base.en` 的文本质量对切分足够（cue 全部正确识别），但正文有少量错词；`small.en` 更好。

## 模型管理

- 默认 `small.en`；设置里可切 `base.en`（更小更快、准确率略低）。
- 目录：`default_data_dir()/models/faster-whisper-<name>/`（开发态是 `data/models/`，打包后是 `%APPDATA%\CETGlassLab\models\`），加进 `.gitignore`。
- 文件：`model.bin` / `config.json` / `tokenizer.json` / `vocabulary.txt`，全部到位后写 `.complete` 标记（内容含文件大小，用于完整性校验）。
- 下载：`https://hf-mirror.com/Systran/faster-whisper-<name>/resolve/main/<file>`，`urllib` + `Range` 续传，写 `.part` 临时文件，进度回调，单文件失败重试 3 次；可用环境变量 `CET_ASR_ENDPOINT` 覆盖镜像地址。
- 下载前 UI 明确告知体积和用途，用户点确认才下。

## UI（新视图 `views/listen_drill.py`，路由 `drill`，导航项「精听」）

1. **顶部**：试卷下拉（只列有音频的导入试卷）+ 状态 pill（`已切 8 段` / `未分析`）+ 主按钮（`开始分析` / `重新分析` / `手动切分`）。
2. **分析中**：进度条 + `已转写 03:21 / 26:18` + 取消按钮；模型未下载时先展示「需下载 small.en（约 484MB）」确认框。
3. **条目列表**：卡片 = 序号 + `label` + `kind` 徽章 + `00:12–03:34`（`fmt_clock`）+ 时长 + `▶ 精听`；展开显示文本行，点某行跳到该句起点。
4. **播放条**：当前条目名、`播放位置/区间时长` 进度、循环开关、`0.75 / 1.0 / 1.25` 倍速、上一条 / 下一条、**「含题目」开关**（关：播 `start → question_start`；开：播到 `end`）。
5. **编辑**：`设为起点` / `设为终点` / `合并下一段` / `在此拆分` / `重命名` / `删除`；任何改动立即写回 JSON（`edited: true`）。
6. **空态**：没有导入试卷 → 引导去「导入试卷」；有试卷但无音频 → 说明该卷没音频。

播放实现：单个 `flet_audio.Audio`，`play(position=start_ms)`；在 `on_position_change` 里判断 `pos >= end - 0.2s`，循环则 `seek(start)` + `play`，否则 `pause`。用 `_guard` 防重入，避免 seek 事件风暴。

## 并发与错误处理

- 分析走 `page.run_task` → `asyncio.to_thread`；进度写线程安全的 dict，另一个 async 任务每 250ms 刷新 UI（避免跨线程直接碰 flet 控件）。
- 取消：`threading.Event`，在 whisper 每段回调里检查，尽早退出。
- 解码失败 → 提示可能是格式问题，建议转 mp3/wav；模型下载失败 → 显示镜像 URL 和「手动放置到 …」路径；音频缺失 → 空态。

## 受影响的文件

- 新增 `cetapp/listening_split.py`（纯逻辑：cue、切分、编辑操作、序列化）
- 新增 `cetapp/listening_media.py`（模型下载/校验、sha1、时长探测、faster-whisper 转写适配）
- 新增 `cetapp/views/listen_drill.py`（视图 + 播放）
- 改 `cetapp/app.py`（路由 `drill`、导航项、「精听」入口）
- 改 `cetapp/paperlib.py`（试卷目录内的 segments 读写、按 paper 找音频）
- 改 `requirements.txt` / `pyproject.toml`（`faster-whisper`、`ctranslate2`、`av`）
- 改 `build.ps1`（隐藏导入/收集二进制）、`README.md`、`.gitignore`
- 新增 `tests/test_listening_split.py`

## 验收标准

1. 用一段**已知边界**的听力音频跑分析：条目数量正确、每条 `start` 与「`Conversation One` 旁白句起点」的误差 ≤ 3 秒、`label` 是 `Conversation 1` / `Passage 1` 这类而不是「第 N 段」。
   基准音频的来源：仓库不带真题音频，所以 QA 用一段**合成对照音频**（Windows SAPI 合成「Conversation One / Questions 1 to 4…」+ 正文，边界写死在生成脚本里，误差可精确度量）；如果用户提供一段真实听力，再补一条真实样本的验证。
2. 点「精听」只在 `[start, end]` 内播放，到点停；开循环能无缝重复；倍速生效。
3. 改边界 / 合并 / 拆分 / 改名后重开应用，结果仍在。
4. 删掉模型目录、无网状态下：能手动打点建条目并播放。
5. `python -m unittest discover -s tests` 全绿（含新测试）。
6. `build.ps1` 出 exe，双击能启动，精听页面能打开、能读缓存、能播放。

## 评审后的决定（实现约束）

1. **分析不跟着页面走**：分析任务由 app 级持有（后台线程 + 进度状态挂在 app 上），离开精听页不取消，回来能接上进度和结果；页面离开只暂停播放。这样 5 分钟的分析不会被误点丢掉。
2. **取消 = 丢弃**：取消分析不写 `listening_segments.json`，也不保留半截转写（半套条目比没有更误导）；已下载的模型保留。
3. **时间预算**：目标是一套 26 分钟听力在目标机器上 ≤ 8 分钟跑完。实现后用合成音频实测；若明显超时，默认模型从 `small.en` 降到 `base.en`，并在线程数上做调整。
4. **模型切换不新建设置页**：`small.en` / `base.en` 下拉放在精听页顶部，选择记在 `store.data["asr"]`（新增 key），不碰现有 AI 设置弹窗。
5. **循环的验收口径**：不要求真正无缝（不切音频文件就不可能有零间隙），验收为「到点回到起点、间隙 ≤ 0.3 秒」。
6. **不动模考页的音频生命周期**：`paper_exam.py` 里 Audio 未 release 是既有问题，本次不改。

## 留给实现者的空间

- cue 正则的词表可以按实际音频补充（`announcement`、`advertisement`、`story` 等）。
- UI 间距、配色、图标按现有 `theme.py` 风格自由发挥。
- 「跳过旁白/题目朗读」先只做徽章显示，不做跳过按钮。
- 工具页的入口位置：与「错题」「单词」并排的顶部导航项（窄屏自动收图标，沿用 `nav_item` 的 `compact` 逻辑）。
