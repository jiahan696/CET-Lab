# CET Glass Lab · 大学英语四六级全真模考系统

[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Flet](https://img.shields.io/badge/Flet-1.0.5-02569B.svg)](https://flet.dev/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

液态玻璃（Glassmorphism）风格的四六级模考桌面应用。Python / Flet 响应式 UI，桌面端与 Flet 移动端共用一套代码；无后端、无需登录，学习数据与导入试卷全部保存在本地 JSON。

![学习仪表盘](docs/screenshot-dashboard-v3.png)

> **仓库不附带官方真题 PDF、答案 PDF 或听力音频。** 这些材料可能受版权保护，请使用你自己合法获取的材料，通过应用内的「导入试卷」功能导入。内置的 45 道专项题为本项目自建的四六级风格题目。

## 功能

### 1. 学习仪表盘
- 模考记录、平均正确率、错题数、累计练习。
- 专项刷题 / 全真模拟 / 错题本 / 历史成绩四个主入口。
- 未完成试卷自动恢复提示；单词本与 AI 设置入口。

### 2. 全真模拟考试
- 从「导入试卷」生成的试卷库中选择试卷，支持四级 125 分钟、六级 130 分钟。
- **严格倒计时**：到点自动交卷；离开考试页后由全局 watchdog 继续计时。
- **写作**：题目 + 大文本输入，实时保存。
- **听力**：进入听力 section 自动播放音频，播放期间没有暂停按钮；音频进度可见。
- **阅读**：左侧完整原文（每段首行缩进两格，可独立上下滚动），右侧顶部是放大的选词词库 / 段落提示（段落提示显示完整首句，悬停可看全段），下方展示当前篇章的全部题目；左右独立滚动。支持选词填空 A-O、段落匹配 A-O、仔细阅读 A-D。
- **翻译**：中文全文 + 大文本输入，实时保存。
- 每次作答、跳题、标记、写作/翻译输入都会写入本地 JSON；关闭程序重新打开可继续。
- 交卷后客观题即时计分；写作/翻译可由 AI 按 15 分制评分，输出总分、单项分、客观题正确率与反馈。
- 支持**无听力试卷**（例如部分六级第三套 PDF 明确不提供听力）：听力可为 0 题，阅读/写作/翻译仍正常计分。

### 3. 专项刷题
- 听力 / 阅读 / 翻译三类；四级/六级筛选。
- 做完一题立即显示标准答案和详细解析；错题自动进入错题本。
- 内置 45 道四六级真题风格题（听力 15 / 阅读 20 / 翻译 10，含 6 道多选）。

### 4. AI 实时划词翻译 + 单词本（鼠标附近小窗）
- 在阅读原文、翻译原文、写作题目或专项材料中选中英文，700ms 防抖后调用外部配置 AI 翻译。
- **鼠标附近小浮窗**显示翻译：词性、音标、中文释义、例句，可一键加入**单词本**；60 秒无操作自动关闭。
- 划词翻译仅依靠外部配置 AI（不走 TeleAgent）；未配置时小窗内引导去「AI 设置」。
- 单词本支持移除单条、清空全部，记录来源、查询次数与收藏时间；可导出 PDF。

### 5. AI 写作 / 翻译评分（双通道：TeleAgent 桥 / 外部 AI）
- v1.4.0：交卷时有主观题作答先弹选择框——TeleAgent（评分任务落桥+唤醒，写回自动合并）或外部 AI（15 分制评分后折算为 106.5 分；单题失败自动转桥兜底）；超时自动交卷按可用通道自动处理。
- 外部 AI 通道交卷时并行评分。
- 结果页展示 AI 总评、优点、提升建议和修改示例。
- AI 未配置或请求失败时仍可完成交卷，并记录评分错误。
- **TeleAgent 桥接**：AI 未配置时交卷会生成 `ai_bridge/pending/` 评分任务；在 TeleAgent 中用 `sjzu-cet-express` 技能按同一 15 分制评分后写回 `ai_bridge/done/`，本应用启动时或结果页点「合并 TeleAgent 评分」即可回填历史成绩。全程零网络协议，只交换本地 JSON 文件。

### 6. 试卷导入（双通道：TeleAgent 桥 / 外部配置 AI）
- 上传：真题 PDF（必填）、答案解析 PDF（可选）、听力音频（可选）。
- **v1.4.0 起导入先弹选择框**：① **TeleAgent 处理**（推荐，随时可用）——落导入任务后自动唤醒 TeleAgent 客户端，触发语已预填剪贴板，粘贴发送即解析，完成后自动入库；② **外部配置 AI 处理**——本机 pypdf 提取 + 扫描件视觉识别 + 结构解析 + AI 解析/范文增强（未配置 API 时该选项置灰，可一键去配置）；AI 导入失败不再自动转桥，提示重选通道。
- 规则引擎（移植自 sjzu-cet-express 技能）（移植自 `sjzu-cet-express` 技能引擎）：pdftotext/PyMuPDF/pypdf 三级提取 + 结构规则解析 + KEYS 栅格抽样校验，零 AI、秒级；提取不全时精确报出缺失题号并自动回退原 pypdf + AI 视觉/补全链路（行为与旧版一致）。
- 导入前可设置试卷名称、级别、答题时间。
- 输出固定模板 `cet-glass-paper/v1`，见 [`docs/paper_template.json`](docs/paper_template.json) 与 [`docs/IMPORT_FORMAT.md`](docs/IMPORT_FORMAT.md)。
- 试卷 JSON 与音频保存在本地，可整体复制/备份。
- **与 TeleAgent 技能互通**：`sjzu-cet-express` 技能解析出的试卷可直接写入 `papers/<id>/paper.json`，本应用重载即可见；CLI 自检：`python -m cetapp.rules_engine --paper <pdf|txt>`。
- **TeleAgent 导入桥**：本地引擎解析失败且本应用未配置 AI 时（扫描件、非标准结构），导入对话框会自动生成 `ai_bridge/pending/` 导入任务（含 PDF/音频路径）；在 TeleAgent 中说「处理四六级导入任务」，技能按规则引擎/会话解析出试卷写回 done，回到本应用重进导入页或重启即自动合并入库。试卷导入对无 API Key 用户完全开放。

### 7. 报告中心（TeleAgent 报告桥）
- 新增「报告」页：TeleAgent 生成的试卷解析、错题归纳等 Markdown 报告写入 `notes/<id>.json`，应用内直接渲染阅读，支持刷新/删除，读活文件无需重启。
- 错题本新增「错题归纳」按钮：把当前错题（题干/选项/正误/错次/卷内解析）打包成自包含报告任务，到 TeleAgent 说「处理四六级报告任务」即可生成归纳报告。
- 试卷卡新增「解析」按钮：发起整卷解析报告任务（任务内嵌阅读文本与题目，TeleAgent 无需 PDF 即可出词频/长难句统计与逐题注解）。

### 8. 错题本 / 历史成绩
- 错题本支持重做、单条移除、一键清空；重做正确后可移出。
- 历史成绩保存每次模考，最近 10 次趋势图，记录写作/听力/阅读/翻译单项分与 AI 反馈。

### 9. 精听（听力切割）· 独立小工具
- 「精听」页把一套试卷的整段听力自动切成 `Conversation 1` / `Passage 1` / `Recording 1` … 条目，一个对话单独循环听。
- 自动切分靠本地语音识别（`faster-whisper` + `ctranslate2`，CPU 推理，无需联网），识别旁白里的 `Conversation One`、`Questions 1-4 are based on…` 与长停顿来定边界。
- 每条自动切出「正文」与「题目朗读」两段区间：默认只循环正文，可一键切到「含题目」。
- 切错可手动修：设为起点 / 设为终点 / 拆分 / 合并下一条 / 改名 / 删除；结果存在试卷目录的 `listening_segments.json`，下次直接读。
- 没有模型、没网或不想用自动切分时，可以「手动切分」，自己边听边打点。
- **与仿真模考完全独立**：模考流程不读也不写这些数据，精听只是像错题本一样的独立工具。

### 10. 查词 + 词库导出（v1.4.0）
- **内置离线词库**：四级 4031 词 / 六级 2605 词（v1.4.1 基于 ECDICT 大纲标签扩充：核心词库含词根/主题/频级，大纲词含音标/词性/释义），完全离线。
- 学习页新增「查词」分段：输入即前缀联想，词条卡显示频级/级别徽标与词根记忆点，可一键加入单词本。
- **AI 例句与派生词**：词条卡一键让外部 AI 生成四六级语境的中英例句与派生词族（未配置 AI 时置灰）。
- **词库导出**（单词本页）：导出所有四级/六级单词、四级/六级高频词 1500（高频优先取足 1500），UTF-8-BOM CSV 落 <数据目录>/exports/ 并自动打开，Excel 可直接编辑。

## 技术结构

```
main.py                     Flet 入口
cetapp/
  app.py                    应用壳、路由、导航、AI 设置、划词翻译、全局超时、桥接回填
  paperlib.py               试卷库、cet-glass-paper/v1 校验、710 分制评分
  rules_engine.py           规则引擎：三级 PDF 提取→结构解析（gaps 即停）→校验→转换器
  skill_bridge.py           TeleAgent 数据桥（评分/导入/报告三类 pending 任务 + 历史回填）
  notes.py                  报告中心存储（notes/*.md 报告的读写校验）
  pdf_import.py             导入编排：规则引擎优先，pypdf+AI 链路回退，AI 增强
  ai_agent.py               OpenAI-compatible AI 网关（翻译/评分/视觉）
  scoring.py                计时、会话、内置 45 题库评分
  exam_service.py           交卷用例（历史 + 错题 + 清空会话，单次落盘）
  listening_split.py        精听：旁白/停顿切分、条目编辑、播放区间（纯函数）
  listening_media.py        精听：模型下载、PyAV 解码、faster-whisper 转写
  listening_jobs.py         精听：后台分析任务（进度/取消/跨页面保活）
  views/listen_drill.py     精听工作台（切分 + 循环播放 + 手动修边界）
  store.py                  用户数据/错题/单词本/历史 JSON 原子读写
  questions.py              内置题库加载与校验
  question_data.py          随包兜底题库
  views/paper_exam.py       全真模考（写作/听力/阅读/翻译）
  views/import_paper.py    试卷导入 UI
  views/wordbook.py         单词本
  views/...                 仪表盘、专项、错题、历史、成绩
assets/
  questions.json            45 道专项题库
  papers/                   自行放置有再分发权的试卷；仓库默认不含真题
  app.ico / app_icon.png
docs/
  paper_template.json       固定导入模板
  IMPORT_FORMAT.md          导入字段说明
  AI_INTEGRATION.md         AI 接入说明
tests/                      单元测试（含自建 demo 试卷 fixture 与规则引擎/桥接测试）
```

- **UI**：Flet 1.0（Flutter 渲染），`ResponsiveRow`、可滚动分栏、窄屏自动叠放；顶部导航在窄屏自动收成图标模式。
- **音频**：`flet-audio` 1.0.5；听力音频作为本地文件播放，界面上没有暂停控件。
- **PDF**：导入链三级提取（pdftotext → PyMuPDF 可选 → pypdf）；扫描页图片由 `Pillow` 处理后交给 AI 视觉模型转写（仅回退链路）。
- **持久化**：标准库 JSON，临时文件 + `os.replace` 原子替换；文件损坏自动备份并重建。
- **Windows 标题栏**：通过 DWM immersive dark mode 让最小化/最大化/关闭按钮在浅色玻璃主题下保持可见。

## 快速开始

需要 Python 3.10+（开发环境已验证 3.14.7）。

```powershell
git clone <your-repo-url>
cd cet-glass-lab
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
flet run main.py
```

或：

```powershell
python main.py
```

进入 **全真模考 → 导入试卷**，上传自己的题卷/答案/音频即可开始。

## AI 配置（可选）

点击顶部 **AI**，或仪表盘的「AI 设置」，填写：

- Base URL：例如 `https://api.deepseek.com/v1`
- 模型：例如 `deepseek-flash`（需要图片输入才能识别扫描版 PDF）
- API Key
- 启用 AI

API Key 只保存在本机：

| 场景 | 配置路径 |
|---|---|
| 开发 | `data/ai_config.json` |
| exe | `%APPDATA%\CETGlassLab\ai_config.json` |

也可以复制 [`docs/ai_config.example.json`](docs/ai_config.example.json) 后填写。**不要提交 `data/ai_config.json` 或任何真实 Key。** 详细说明见 [`docs/AI_INTEGRATION.md`](docs/AI_INTEGRATION.md)。

## 数据存储

| 内容 | 路径 |
|---|---|
| 用户数据（历史/错题/单词本/进行中的考试） | 开发：`data/user_data.json`；exe：`%APPDATA%\CETGlassLab\user_data.json` |
| 导入试卷 | 同目录 `papers/<id>/paper.json` + 音频 |
| AI 配置 | `ai_config.json` |

`data/` 下的运行时文件都已在 `.gitignore` 中忽略。删除 `user_data.json` 会重置用户数据，不影响导入的试卷文件。

## 打包 Windows exe

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

产物：`dist\CET-Glass-Lab.exe`。脚本会先编译检查、跑单元测试，再通过 `flet pack` / PyInstaller 打包单文件 exe。

> **精听不打包识别模型。** exe 里只有推理运行时（约 +90 MB）；第一次点「开始分析」时按需下载 `small.en`（约 484 MB，走 `hf-mirror.com`，可用环境变量 `CET_ASR_ENDPOINT` 换镜像）到 `%APPDATA%\CETGlassLab\models\`，之后可完全离线使用。只想练手也可以直接「手动切分」，不下载任何模型。

打包产物不建议提交到 Git；请在 GitHub Releases 中发布。

## 测试

```powershell
python -m unittest discover -s tests -v
```

当前 17 个测试：45 题库校验、全对/空卷评分、多选精确匹配、计时、JSON 持久化、错题、原子交卷、损坏恢复、AI 未配置离线、AI JSON 解析、单词本持久化、自建 demo 试卷评分、导入试卷保存。

## 项目约定

- 不提交官方真题原文、答案、听力音频或扫描页；示例/测试使用自建内容。
- 不提交 API Key、用户历史、错题、单词本、导入试卷。
- 提交前运行 `python -m unittest discover -s tests`。
- 详见 [`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`SECURITY.md`](SECURITY.md)。

发布到 GitHub 的检查清单与建议设置见 [`docs/PUBLISHING.md`](docs/PUBLISHING.md)。

## License

代码以 [MIT License](LICENSE) 开源。第三方依赖与素材说明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

本项目与教育部教育考试院 / NEEA 无关联；CET 是其各自权利人的商标/考试名称，仅用于描述兼容的练习场景。

> AI生成
