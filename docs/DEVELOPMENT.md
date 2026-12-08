# 开发接手说明

给拿到源码包、准备在这个项目上继续开发的人。

## 环境

- Windows 10/11，Python 3.10+（开发与打包验证过 3.14.7）。
- 不需要 Node、不需要 ffmpeg；音频解码用 PyAV 自带二进制。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## 运行

```powershell
python main.py          # 桌面包（Flet 内置窗口）
```

开发态数据写在仓库的 `data/` 下（`user_data.json`、`papers/`、`models/`），打包后写到 `%APPDATA%\CETGlassLab\`。`data/` 整个目录都在 `.gitignore` 里，不要把真题、音频、模型提交进仓库。

## 测试

```powershell
python -m unittest discover -s tests
```

72 个用例：切分/编辑/播放区间、模型校验、后台任务、视图回调接线、原有核心逻辑。改完任何一块先跑这个。

## 打包

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

- 产物 `dist\CET-Glass-Lab.exe`（单文件，约 152 MB）。
- **`build.ps1` 必须保持 UTF-8 with BOM**：Windows PowerShell 5.1 读无 BOM 的 UTF-8 会把中文参数解析坏，报 `UnexpectedToken`。用编辑器改完确认一下编码。
- `flet pack` 自己的参数里没有 `--collect-*`，额外的 PyInstaller 参数要用 `--` 透传（脚本里已有示例）。
- 识别模型**不打进 exe**，首次「开始分析」时按需下载到用户目录。

## 代码地图

```
main.py                      入口（ft.run）
cetapp/
  app.py                     应用壳、路由、顶部导航、AI 设置、划词翻译、全局 watchdog
  theme.py                   液态玻璃设计系统（glass_card / pill / action_button / progress_track …）
  store.py                   user_data.json（历史/错题/单词本/练习/进行中考试）
  paperlib.py                试卷库：paper.json v1、音频定位、精听切分缓存读写
  questions.py / question_data.py   内置 45 题题库
  scoring.py / exam_service.py      计分与交卷用例
  pdf_import.py / ai_agent.py       PDF 导入（AI 视觉 OCR）与 OpenAI 兼容网关
  listening_split.py         精听：旁白/停顿切分、条目编辑、播放区间（纯函数，无 IO）
  listening_media.py         精听：模型下载与校验、PyAV 解码、faster-whisper 转写
  listening_jobs.py          精听：后台分析任务（进度/取消/跨页面保活）
  views/                     各页面（dashboard / paper_exam / listen_drill / …）
docs/                        模板、导入格式、AI 接入、精听设计文档与实施计划
tests/                       unittest 套件
tools/                       check_split.py：对任意音频跑真实切入并打印条目
```

## 精听（本次新增）

- 设计：`docs/superpowers/specs/2026-12-06-listening-segment-design.md`
- 实施计划：`docs/superpowers/plans/2026-12-06-listening-segment.md`
- 数据：`papers/<id>/listening_segments.json`，schema `cet-glass-listening/v1`；
  `items[]` 每条有 `start/end/label/kind/question_start/question_end/lines[]`。
- 模型：默认 `small.en`（约 484 MB），可选 `base.en`（约 145 MB），下载源默认
  `https://hf-mirror.com`，可用环境变量 `CET_ASR_ENDPOINT` 覆盖。
- 手动验证：

```powershell
python tools\check_split.py "任意听力.mp3" --model base.en --paper-id 你的试卷id
```

## 几个容易踩的坑

1. **按钮回调签名**：`theme.action_button(on_click=...)` 是零参调用；`ft.IconButton` / `ft.TextButton` 会传事件。混用就会 `missing 1 required positional argument: '_e'`（已加接线测试防回归）。
2. **DPI 缩放**：这台机器 150% 缩放下，`page.width` 给的是物理像素，而 Flutter 按 1.5 倍渲染；直接拿它算宽度会把右侧控件挤出窗口。精听页用 `_card_width()` 做换算，新页面照抄。
3. **`ft.Row(wrap=True)` 在这里不会可靠换行**：需要换行就拆成多行 `Row`（精听工具栏就是这么做的），或者用 `ResponsiveRow + col`。
4. **faster-whisper 自带的 `decode_audio` 与 PyAV 19 不兼容**（`metadata_errors` 参数被移除），本项目自己用 `av.AudioResampler` 解码后把 ndarray 传给 `model.transcribe`，不要换回官方解码。
