"""skill_bridge.py — TeleAgent（sjzu-cet-express 技能）数据桥。

双向文件桥（零网络、零协议），三类任务共用 ``ai_bridge/`` 目录：
  * **score**：交卷后写作/翻译评分（AI 未配置或 AI 评分失败时落 pending，
    技能评完写 done）；
  * **parse**：试卷导入（本地规则引擎或 exe 内 AI 解析失败时落 pending；
    TeleAgent 解析出 ``cet-glass-paper/v1`` 写 done；exe 启动/手动合并入库）；
  * **note**：报告任务（错题归纳/试卷解析），exe 发起落 pending；技能生成
    Markdown 报告写入 ``notes/``（报告中心实时读取，无需合并）。

TeleAgent 客户端拉起（exe 知道 agent 在哪）：
  * ``find_teleagent()`` 探测 TeleAgent 桌面客户端：用户自定义
    ``<data_dir>/agent_path.json`` → 常见安装位 → 注册表卸载项；
  * ``wake_teleagent()`` 事件驱动唤醒（v1.2.4 起替代定时任务轮询）：任务落
    pending 的瞬间把触发语预填剪贴板，并经官方 deep link
    ``teleai-cowork://open`` 拉起/聚焦客户端（失败回退 exe 拉起）；
    用户在 TeleAgent 中 Ctrl+V 回车（或直接说触发语）即单轮处理。
    TeleAgent 已在运行时由客户端自身单实例机制聚焦已有窗口。

目录约定：
  * ``ai_bridge/pending/<task_id>.json`` — exe 发起的任务；
  * ``ai_bridge/done/<task_id>.json``    — 技能侧写回的结果；
  * ``ai_bridge/archive/``               — 合并完成后的归档；
  * ``notes/<note_id>.json``             — 报告中心展示的学习报告（Markdown）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .store import Store
from .utils import now_iso, uid

BRIDGE_SCHEMA = "cet-teleagent-bridge/v1"
PAPER_SCHEMA = "cet-glass-paper/v1"
BRIDGE_DIR_NAME = "ai_bridge"
PENDING = "pending"
DONE = "done"
ARCHIVE = "archive"

# TeleAgent 官方 deep link（注册协议 teleai-cowork://，拉起或聚焦客户端）。
DEEPLINK_OPEN = "teleai-cowork://open"
# 各桥任务的触发语（与 sjzu-cet-express 技能能力路由的触发词一致）。
TRIGGER_BRIDGE = {
    "score": "评分四六级任务",
    "parse": "处理四六级导入任务",
    "note": "处理四六级报告任务",
}
DEFAULT_TRIGGER = "处理四六级任务"


# ---------------------------------------------------------------- TeleAgent 客户端探测与拉起

def _teleagent_common_candidates() -> list[Path]:
    candidates: list[Path] = []
    roots: list[Path] = []
    pf = os.getenv("ProgramFiles")
    pf86 = os.getenv("ProgramFiles(x86)")
    la = os.getenv("LOCALAPPDATA")
    if pf:
        roots.append(Path(pf))
    if pf86:
        roots.append(Path(pf86))
    if la:
        roots.append(Path(la) / "Programs")
        roots.append(Path(la))
    for r in roots:
        candidates.append(r / "TeleAgent" / "TeleAgent.exe")
    # 自定义盘符兜底（如 E:\Program Files\TeleAgent）
    for drive in ("C", "D", "E", "F"):
        candidates.append(Path(f"{drive}:/") / "Program Files" / "TeleAgent" / "TeleAgent.exe")
    return candidates


def find_teleagent(data_dir: Path | str | None = None) -> Path | None:
    """探测 TeleAgent 桌面客户端 exe；找不到返回 None（不抛异常）。

    优先级：``<data_dir>/agent_path.json`` 用户自定义 → 常见安装位 → 注册表卸载项。
    """
    if data_dir is not None:
        override = Path(data_dir) / "agent_path.json"
        if override.is_file():
            try:
                raw = json.loads(override.read_text(encoding="utf-8-sig"))
                custom = str(raw.get("path", "")).strip()
                if custom and Path(custom).is_file():
                    return Path(custom)
            except (OSError, json.JSONDecodeError):
                pass
    for c in _teleagent_common_candidates():
        if c.is_file():
            return c
    try:
        import winreg  # Windows only；打包平台恒可用，失败静默

        base = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base):
            pass
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
            index = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(root, sub) as key:
                        try:
                            name = str(winreg.QueryValueEx(key, "DisplayName")[0])
                        except OSError:
                            continue
                        if "TeleAgent" not in name:
                            continue
                        for value_name in ("DisplayIcon", "InstallLocation"):
                            try:
                                val = str(winreg.QueryValueEx(key, value_name)[0]).strip().strip('"')
                            except OSError:
                                continue
                            probe = Path(val.split(",")[0].strip())
                            if probe.suffix.lower() == ".exe" and probe.is_file():
                                return probe
                            bundled = probe / "TeleAgent.exe"
                            if bundled.is_file():
                                return bundled
                except OSError:
                    continue
    except Exception:
        pass
    return None


def launch_teleagent(data_dir: Path | str | None = None) -> Path | None:
    """拉起（或聚焦已运行的）TeleAgent 客户端；成功返回其路径，失败返回 None。

    仅由用户在界面上主动点击触发；客户端已在运行时由其单实例机制聚焦窗口。
    """
    exe = find_teleagent(data_dir)
    if exe is None:
        return None
    try:
        os.startfile(str(exe))  # noqa: S606 - 用户主动触发的官方客户端
        return exe
    except OSError:
        return None


def _set_clipboard_text_windows(text: str) -> bool:
    """把触发语写入系统剪贴板（CF_UNICODETEXT，纯 ctypes 零依赖）。

    供用户在 TeleAgent 窗口 Ctrl+V 回车即发；任何失败都静默返回 False，
    不影响任务落盘主流程。剪贴板可能被其他进程短暂占用：小重试若干次。
    """
    try:
        import ctypes
        import time as _time

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        GMEM_MOVEABLE = 0x0002
        CF_UNICODETEXT = 13
        # 64 位下必须显式声明 restype，否则指针/句柄被截断成 c_int 导致静默失败。
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]

        opened = False
        for _ in range(6):  # 剪贴板被占用时重试（合计约 150ms）
            if user32.OpenClipboard(0):
                opened = True
                break
            _time.sleep(0.03)
        if not opened:
            return False
        try:
            user32.EmptyClipboard()
            buf = ctypes.create_unicode_buffer(text)
            size = ctypes.sizeof(buf)
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            if not handle:
                return False
            locked = kernel32.GlobalLock(handle)
            if not locked:
                kernel32.GlobalFree(handle)
                return False
            try:
                ctypes.memmove(locked, ctypes.addressof(buf), size)
            finally:
                kernel32.GlobalUnlock(handle)
            if user32.SetClipboardData(CF_UNICODETEXT, handle):
                return True
            kernel32.GlobalFree(handle)
            return False
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


def wake_teleagent(
    data_dir: Path | str | None = None,
    *,
    kind: str = "",
    phrase: str = "",
) -> dict[str, Any]:
    """事件驱动唤醒（v1.2.4）：任务落 pending 的瞬间立即调用，替代定时任务轮询。

    步骤（尽力而为，任何一步失败都不抛异常、影响不到任务落盘）：
      1. 把对应链路的触发语预填剪贴板（用户到 TeleAgent 按 Ctrl+V 回车即发）；
      2. 经官方 deep link ``teleai-cowork://open`` 拉起/聚焦 TeleAgent 客户端；
      3. deep link 不可用时回退 ``launch_teleagent()``（agent_path.json/常见
         安装位/注册表探测 → os.startfile）。

    返回 ``{"launched": bool, "method": "deeplink"|"exe"|"", "clipboard": bool,
    "exe": str}``，供弹窗文案按实际结果提示。
    """
    result: dict[str, Any] = {"launched": False, "method": "", "clipboard": False, "exe": ""}
    trigger = phrase.strip() or TRIGGER_BRIDGE.get(kind, DEFAULT_TRIGGER)
    result["trigger"] = trigger
    if trigger:
        result["clipboard"] = _set_clipboard_text_windows(trigger)
    try:
        os.startfile(DEEPLINK_OPEN)  # noqa: S606 - 官方注册协议，拉起或聚焦客户端
        result.update(launched=True, method="deeplink")
    except Exception:
        exe = launch_teleagent(data_dir)
        if exe is not None:
            result.update(launched=True, method="exe", exe=str(exe))
    return result


def bridge_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / BRIDGE_DIR_NAME


def _sub(data_dir: Path | str, name: str) -> Path:
    d = bridge_dir(data_dir) / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def write_score_task(
    data_dir: Path | str,
    *,
    level: str,
    paper_id: str,
    paper_title: str,
    writing_prompt: str,
    writing_answer: str,
    word_limit: tuple[int, int] | list[int],
    translation_prompt: str,
    translation_answer: str,
    translation_reference: str = "",
) -> dict[str, Any]:
    """AI 不可用时交卷：写 pending 评分任务（只写文件，不阻塞交卷）。"""
    task = {
        "schema": BRIDGE_SCHEMA,
        "kind": "score",
        "task_id": "score-" + uid()[:10],
        "status": "pending",
        "created_at": now_iso(),
        "level": level,
        "paper": {"id": paper_id, "title": paper_title},
        "writing": {
            "prompt": writing_prompt,
            "answer": writing_answer,
            "word_limit": list(word_limit),
            "scoring": "CET 写作 15 分制（rubric-cet.md）：分数+档次+依据+建议",
        },
        "translation": {
            "prompt": translation_prompt,
            "answer": translation_answer,
            "reference": translation_reference,
            "scoring": "CET 翻译 15 分制（rubric-cet.md）：分数+档次+依据+建议",
        },
    }
    _atomic_write_json(_sub(data_dir, PENDING) / f"{task['task_id']}.json", task)
    return task


# ---------------------------------------------------------------- parse（试卷导入桥）

def write_parse_task(
    data_dir: Path | str,
    *,
    title: str,
    level: str,
    duration_sec: int,
    question_pdf: Path | str,
    answer_pdf: Path | str | None = None,
    audio_path: Path | str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """本地解析失败且 AI 未配置：写 pending 导入任务，由 TeleAgent 解析。"""
    task = {
        "schema": BRIDGE_SCHEMA,
        "kind": "parse",
        "task_id": "parse-" + uid()[:10],
        "status": "pending",
        "created_at": now_iso(),
        "paper": {"title": title, "level": level, "duration_sec": duration_sec},
        "files": {
            "question_pdf": str(Path(question_pdf)) if question_pdf else "",
            "answer_pdf": str(Path(answer_pdf)) if answer_pdf else "",
            "audio": str(Path(audio_path)) if audio_path else "",
        },
        "reason": reason or "本地规则引擎解析失败（扫描件或非标准结构）",
        "trigger": TRIGGER_BRIDGE["parse"],
        "hint": "CET-Lab 导入任务：任务落盘瞬间已自动唤醒 TeleAgent（触发语已预填剪贴板）。由 sjzu-cet-express 技能走 bridge_parse 解析链产出校验通过的 cet-glass-paper/v1 后 done 写回。",
    }
    _atomic_write_json(_sub(data_dir, PENDING) / f"{task['task_id']}.json", task)
    return task


# ---------------------------------------------------------------- note（报告桥）

def _paper_text_payload(paper: dict[str, Any]) -> dict[str, Any]:
    """把试卷抽成自包含文本载荷（技能端无需 PDF 即可做词频/长难句统计）。"""
    passages: list[dict[str, Any]] = []
    for i, passage in enumerate(paper.get("reading", {}).get("passages", []) or [], 1):
        passages.append(
            {
                "no": i,
                "title": passage.get("title", ""),
                "material": passage.get("material", "") or "",
                "bank": passage.get("bank", []) or [],
                "questions": [
                    {
                        "id": q.get("id") or q.get("number", ""),
                        "stem": q.get("question") or q.get("stem", ""),
                        "options": q.get("options", []) or [],
                    }
                    for q in passage.get("questions", []) or []
                ],
            }
        )
    writing = paper.get("writing") or {}
    translation = paper.get("translation") or {}
    return {
        "passages": passages,
        "writing_prompt": writing.get("prompt", ""),
        "translation_prompt": translation.get("prompt", ""),
    }


def write_note_task(
    data_dir: Path | str,
    *,
    note_type: str,
    title: str,
    level: str = "",
    paper: dict[str, Any] | None = None,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """发起报告生成任务（pending，kind=note）。

    * ``note_type="analysis"``：整卷解析，``paper`` 传完整试卷 JSON（内嵌
      阅读文本与题目，任务自包含，TeleAgent 无需再找 PDF）；
    * ``note_type="error"``：错题归纳，``items`` 传错题明细（题干/选项/
      正误/错次），由错题本视图组装。
    """
    payload: dict[str, Any] = {}
    if note_type == "analysis":
        payload = _paper_text_payload(paper or {})
    elif note_type == "error":
        payload = {"items": items or []}
    else:
        raise ValueError("note_type 仅支持 analysis / error")
    task = {
        "schema": BRIDGE_SCHEMA,
        "kind": "note",
        "note_type": note_type,
        "task_id": "note-" + uid()[:10],
        "status": "pending",
        "created_at": now_iso(),
        "level": level,
        "title": title,
        "paper": paper_meta(paper) if paper else {},
        "payload": payload,
        "trigger": TRIGGER_BRIDGE["note"],
        "hint": "CET-Lab 报告任务：任务落盘瞬间已自动唤醒 TeleAgent（触发语已预填剪贴板）。由 sjzu-cet-express 技能走 bridge_note 草稿+模板链生成报告，成品写入 notes/。",
    }
    _atomic_write_json(_sub(data_dir, PENDING) / f"{task['task_id']}.json", task)
    return task


def paper_meta(paper: dict[str, Any] | None) -> dict[str, Any]:
    meta = (paper or {}).get("paper", {})
    return {
        "id": meta.get("id", ""),
        "title": meta.get("title", ""),
        "level": meta.get("level", ""),
    }


def pending_note_tasks(data_dir: Path | str, *, note_type: str | None = None) -> list[dict[str, Any]]:
    """待处理报告任务（用于按钮去重与报告中心的提示条）。"""
    out: list[dict[str, Any]] = []
    for task in list_pending_tasks(data_dir, kind="note"):
        if note_type and task.get("note_type") != note_type:
            continue
        out.append(task)
    return out


def list_pending_tasks(data_dir: Path | str, *, kind: str | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in sorted(_sub(data_dir, PENDING).glob("*.json")):
        try:
            task = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if task.get("schema") != BRIDGE_SCHEMA:
            continue
        if kind and task.get("kind") != kind:
            continue
        if task.get("kind") in ("score", "parse", "note"):
            out.append(task)
    return out


def _normalize_subjective(raw: dict[str, Any] | None, kind: str) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    try:
        score15 = float(data.get("score_15", 0))
    except (TypeError, ValueError):
        score15 = 0.0
    score15 = max(0.0, min(15.0, score15))
    return {
        "kind": kind,
        "score_15": round(score15, 1),
        "score_106": round(score15 / 15.0 * 106.5, 1),
        "feedback": str(data.get("feedback", "")).strip(),
        "strengths": [str(x) for x in (data.get("strengths") or [])][:5],
        "improvements": [str(x) for x in (data.get("improvements") or [])][:5],
        "corrected_excerpt": str(data.get("corrected_excerpt", "")).strip(),
    }


def write_done(
    data_dir: Path | str,
    task_id: str,
    *,
    writing: dict[str, Any] | None,
    translation: dict[str, Any] | None,
) -> Path:
    """技能侧评完写 done 文件（exe 启动/手动合并时回填历史成绩）。"""
    pending = bridge_dir(data_dir) / PENDING / f"{task_id}.json"
    task: dict[str, Any] = {"task_id": task_id, "record_id": "", "level": "", "paper": {}}
    if pending.is_file():
        try:
            task = json.loads(pending.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            pass
    done = {
        "schema": BRIDGE_SCHEMA,
        "kind": "score",
        "task_id": task_id,
        "record_id": task.get("record_id", ""),
        "scored_by": "TeleAgent · sjzu-cet-express（15 分制 rubric-cet.md）",
        "scored_at": now_iso(),
        "writing": _normalize_subjective(writing, "writing"),
        "translation": _normalize_subjective(translation, "translation"),
    }
    path = _sub(data_dir, DONE) / f"{task_id}.json"
    _atomic_write_json(path, done)
    return path


def _recompute_record(record: dict[str, Any]) -> dict[str, Any]:
    sections = record.get("sections") or {}
    total = round(sum(float(v or 0) for v in sections.values()), 1)
    record["score"] = total
    return record


def merge_done_scores(store: Store, data_dir: Path | str) -> tuple[int, list[dict[str, Any]]]:
    """合并 done 评分到历史成绩；文件移入 archive。返回 (合并条数, 更新的记录列表)。"""
    done_dir = bridge_dir(data_dir) / DONE
    if not done_dir.is_dir():
        return 0, []
    merged = 0
    updated: list[dict[str, Any]] = []
    for path in sorted(done_dir.glob("*.json")):
        try:
            done = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if done.get("schema") != BRIDGE_SCHEMA or done.get("kind") != "score":
            continue
        task_id = str(done.get("task_id", ""))
        record_id = str(done.get("record_id", ""))
        record = None
        for row in store.data.get("history", []):
            if not isinstance(row, dict):
                continue
            if (task_id and row.get("bridge_task_id") == task_id) or (
                record_id and row.get("id") == record_id
            ):
                record = row
                break
        if record is None:
            # 没有匹配的历史记录：归档避免反复扫描，但不计入合并。
            _archive(path)
            continue
        writing = done.get("writing") or {}
        translation = done.get("translation") or {}
        changed = False
        for key, data in (("writing", writing), ("translation", translation)):
            if data.get("score_15") is None:
                continue
            record[key] = _normalize_subjective(data, key)
            sections = record.setdefault("sections", {})
            sections[key] = round(float(data.get("score_106", 0) or 0), 1)
            changed = True
        if changed:
            record["bridge_scored"] = True
            record["bridge_scored_at"] = done.get("scored_at", now_iso())
            record.pop("ai_scoring_error", None)
            record.pop("bridge_pending", None)
            _recompute_record(record)
            merged += 1
            updated.append(record)
        _archive(path)
    if merged:
        store.save()
    return merged, updated


def _archive(path: Path) -> None:
    archive = path.parent.parent / ARCHIVE
    archive.mkdir(parents=True, exist_ok=True)
    target = archive / path.name
    try:
        os.replace(str(path), str(target))
    except OSError:
        path.unlink(missing_ok=True)


def merge_done_papers(library: Any, data_dir: Path | str) -> tuple[int, list[dict[str, Any]]]:
    """合并 TeleAgent 解析好的试卷（done/kind=parse）入试卷库；文件归档。

    返回 (入库数, 试卷列表)。schema 校验失败的任务直接归档，不中断其余任务。
    """
    done_dir = bridge_dir(data_dir) / DONE
    if not done_dir.is_dir():
        return 0, []
    merged = 0
    papers: list[dict[str, Any]] = []
    for path in sorted(done_dir.glob("*.json")):
        try:
            done = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            _archive(path)
            continue
        if done.get("schema") != BRIDGE_SCHEMA or done.get("kind") != "parse":
            continue
        paper = done.get("paper")
        if not isinstance(paper, dict) or paper.get("schema") != PAPER_SCHEMA:
            _archive(path)
            continue
        try:
            audio = (done.get("audio_path") or "").strip() or None
            saved = library.save_imported(paper, audio_source=Path(audio) if audio else None)
            merged += 1
            papers.append(saved)
        except Exception:
            continue
        _archive(path)
    return merged, papers


def merge_pending_done(store: "Store", library: Any, data_dir: Path | str) -> tuple[int, int, list[dict[str, Any]]]:
    """统一合并入口：评分回填 + 试卷入库。返回 (评分数, 导入数, 新试卷列表)。"""
    n_scores, _records = merge_done_scores(store, data_dir)
    n_papers, papers = merge_done_papers(library, data_dir)
    return n_scores, n_papers, papers
