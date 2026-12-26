#!/usr/bin/env python3
"""Polish an existing FateLoom fulltext markdown into a separate output file.

Safety guarantees:
- The source markdown is opened read-only and never written.
- The target markdown is append-only/resumable using polished chapter markers.
- A progress JSON is written after every completed chapter.

The script uses the project's configured OpenAI-compatible LLM settings from
backend/app/config.py and reads the project's style config from novel_project.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Config  # noqa: E402
from app.utils.llm_client import LLMClient  # noqa: E402


CHAPTER_RE = re.compile(
    r"<!--\s*fateloom-chapter:(?P<number>\d+)\s+begin(?P<attrs>.*?)-->\s*\n"
    r"(?P<content>.*?)"
    r"\n?<!--\s*fateloom-chapter:(?P=number)\s+end\s*-->",
    re.S,
)
POLISHED_MARKER_RE = re.compile(r"<!--\s*fateloom-polished-chapter:(\d+)\s+begin\b")
HEADING_RE = re.compile(r"^\s*(?P<heading>#{1,6}\s+.+?)\s*\n+(?P<body>.*)\s*$", re.S)
CHAPTER_ID_RE = re.compile(r"\bchapter_id=([A-Za-z0-9_\-]+)")


@dataclass
class SourceChapter:
    number: int
    attrs: str
    raw_content: str
    heading: str
    body: str
    start: int
    end: int


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def parse_source_chapters(text: str) -> list[SourceChapter]:
    chapters: list[SourceChapter] = []
    for match in CHAPTER_RE.finditer(text):
        number = int(match.group("number"))
        content = match.group("content").strip()
        heading_match = HEADING_RE.match(content)
        if heading_match:
            heading = heading_match.group("heading").strip()
            body = heading_match.group("body").strip()
        else:
            heading = f"### 第{number}章"
            body = content
        chapters.append(SourceChapter(
            number=number,
            attrs=(match.group("attrs") or "").strip(),
            raw_content=content,
            heading=heading,
            body=body,
            start=match.start(),
            end=match.end(),
        ))
    return chapters


def completed_chapters(output_path: Path) -> set[int]:
    if not output_path.exists():
        return set()
    text = output_path.read_text(encoding="utf-8", errors="replace")
    return {int(item) for item in POLISHED_MARKER_RE.findall(text)}


def is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        cmdline_path = Path(f"/proc/{pid}/cmdline")
        try:
            cmdline = cmdline_path.read_text(encoding="utf-8", errors="replace").replace("\x00", " ")
        except Exception:
            cmdline = ""
        # A reused PID or namespace-visible wrapper must not keep this lock alive.
        return "polish_fulltext_md.py" in cmdline
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class RunLock:
    """Small stale-aware mkdir lock for long append-only polishing runs."""

    def __init__(self, path: Path):
        self.path = path
        self.pid_path = self.path / "pid"
        self.acquired = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.mkdir()
        except FileExistsError:
            pid = 0
            try:
                pid = int(self.pid_path.read_text(encoding="utf-8").strip() or "0")
            except Exception:
                pid = 0
            if pid and is_pid_alive(pid):
                raise RuntimeError(f"another polish run is active: lock={self.path} pid={pid}")
            # Stale lock. Remove only the small lock files we own.
            try:
                if self.pid_path.exists():
                    self.pid_path.unlink()
                self.path.rmdir()
                self.path.mkdir()
            except Exception as exc:
                raise RuntimeError(f"could not clear stale lock: {self.path}: {exc}") from exc
        self.pid_path.write_text(str(os.getpid()), encoding="utf-8")
        self.acquired = True

    def release(self) -> None:
        if not self.acquired:
            return
        try:
            if self.pid_path.exists():
                self.pid_path.unlink()
            self.path.rmdir()
        except Exception:
            pass
        self.acquired = False


def last_completed_chapter(output_path: Path) -> int:
    done = completed_chapters(output_path)
    return max(done) if done else 0


def normalize_gap(gap: str, initial: bool) -> str:
    """Preserve volume markers/headings, but do not copy the source book title."""
    if not gap:
        return ""
    if initial:
        marker = "<!-- fateloom-volume:"
        idx = gap.find(marker)
        if idx >= 0:
            return "\n\n" + gap[idx:].strip() + "\n"
        return "\n\n"
    return gap


def prepare_output(output_path: Path, source_path: Path, project_id: str, source_hash: str) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    marker = "<!-- fateloom-polish-run"
    if output_path.exists():
        existing = output_path.read_text(encoding="utf-8", errors="replace")
        if marker in existing:
            return
        if existing.strip():
            backup = output_path.with_name(output_path.name + f".bak_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}")
            backup.write_text(existing, encoding="utf-8")
    header = (
        "# FateLoom Polished Fulltext\n\n"
        f"<!-- fateloom-polish-run project_id={project_id} source={source_path} "
        f"source_sha256={source_hash} started_at={now_iso()} -->\n\n"
        "> 本文件为独立润色版；源文件未改动。润色原则：不改剧情事实、不新增关键事件、不改角色决定，只提升通顺度、节奏、对白和画面清晰度。\n"
    )
    output_path.write_text(header, encoding="utf-8")


def load_project_style(project_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    project_path = Path(Config.NOVEL_PROJECTS_DIR) / project_id / "novel_project.json"
    if not project_path.exists():
        raise FileNotFoundError(f"novel_project.json not found: {project_path}")
    project = read_json(project_path)
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    preferences = project.get("author_preferences") if isinstance(project.get("author_preferences"), dict) else {}
    return project, style, preferences


def chapter_id_from_attrs(attrs: str) -> str:
    match = CHAPTER_ID_RE.search(attrs or "")
    return match.group(1) if match else ""


def _short_list(value: Any, limit: int = 12) -> list[Any]:
    return list(value[:limit]) if isinstance(value, list) else []


def load_chapter_metadata(chapter: SourceChapter) -> dict[str, Any]:
    """Load fact-bearing chapter metadata as immovable constraints."""
    chapter_id = chapter_id_from_attrs(chapter.attrs)
    if not chapter_id:
        return {}
    path = Path(Config.NOVEL_CHAPTERS_DIR) / chapter_id / "chapter.json"
    if not path.exists():
        return {"chapter_id": chapter_id, "metadata_missing": str(path)}
    raw = read_json(path)
    chapter_request = raw.get("chapter_request") if isinstance(raw.get("chapter_request"), dict) else {}
    return {
        "chapter_id": chapter_id,
        "chapter_number": raw.get("chapter_number"),
        "title": raw.get("title"),
        "summary": raw.get("summary"),
        "scenes": _short_list(raw.get("scenes"), 8),
        "new_information": _short_list(raw.get("new_information"), 12),
        "character_state_changes": _short_list(raw.get("character_state_changes"), 12),
        "foreshadowing_changes": _short_list(raw.get("foreshadowing_changes"), 12),
        "next_chapter_hook": raw.get("next_chapter_hook"),
        "chapter_request": {
            "required_events": _short_list(chapter_request.get("required_events"), 12),
            "appearing_characters": _short_list(chapter_request.get("appearing_characters"), 12),
            "location": chapter_request.get("location", ""),
            "emotional_target": chapter_request.get("emotional_target", ""),
            "conflict_type": chapter_request.get("conflict_type", ""),
            "secrets_to_reveal": _short_list(chapter_request.get("secrets_to_reveal"), 8),
            "secrets_to_hide": _short_list(chapter_request.get("secrets_to_hide"), 8),
            "foreshadowing_to_add": _short_list(chapter_request.get("foreshadowing_to_add"), 8),
            "foreshadowing_to_payoff": _short_list(chapter_request.get("foreshadowing_to_payoff"), 8),
            "ending_hook": chapter_request.get("ending_hook", ""),
        },
    }


def build_project_fact_context(project: dict[str, Any], chapter_metadata: dict[str, Any]) -> dict[str, Any]:
    """Compact world/character facts used to prevent style polishing from drifting."""
    world = project.get("world") if isinstance(project.get("world"), dict) else {}
    characters = project.get("characters") if isinstance(project.get("characters"), list) else []
    req = chapter_metadata.get("chapter_request") if isinstance(chapter_metadata.get("chapter_request"), dict) else {}
    appearing = {str(name) for name in (req.get("appearing_characters") or [])}
    char_rows: list[dict[str, Any]] = []
    for char in characters:
        if not isinstance(char, dict):
            continue
        name = char.get("name") or char.get("character_name")
        if not name:
            continue
        if appearing and str(name) not in appearing and len(char_rows) >= 8:
            continue
        char_rows.append({
            "name": name,
            "role": char.get("role", ""),
            "identity": char.get("identity", ""),
            "speech_style": char.get("speech_style", ""),
            "known_facts": _short_list(char.get("known_facts"), 6),
            "forbidden_knowledge": _short_list(char.get("forbidden_knowledge"), 6),
        })
        if len(char_rows) >= 16:
            break
    return {
        "genre": project.get("genre", ""),
        "core_hook": project.get("core_hook", ""),
        "theme": project.get("theme", ""),
        "world_rules": _short_list(world.get("rules"), 12),
        "factions": _short_list(world.get("factions"), 8),
        "locations": _short_list(world.get("locations"), 10),
        "characters": char_rows,
    }


def _collect_strings(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            out.extend(_collect_strings(item))
    elif isinstance(value, list):
        for item in value:
            out.extend(_collect_strings(item))
    return out


def protected_terms(project_context: dict[str, Any], chapter_metadata: dict[str, Any], original: str) -> list[str]:
    """Names/objects that should survive polishing if present in the original."""
    terms: set[str] = set()

    def add(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if 2 <= len(text) <= 24:
                terms.add(text)

    for char in project_context.get("characters") or []:
        if isinstance(char, dict):
            add(char.get("name"))
            add(char.get("identity"))
    for faction in project_context.get("factions") or []:
        if isinstance(faction, dict):
            add(faction.get("name") or faction.get("title"))
        else:
            add(faction)
    for location in project_context.get("locations") or []:
        if isinstance(location, dict):
            add(location.get("name") or location.get("title"))
        else:
            add(location)

    req = chapter_metadata.get("chapter_request") if isinstance(chapter_metadata.get("chapter_request"), dict) else {}
    for name in req.get("appearing_characters") or []:
        add(name)
    for piece in re.split(r"[、,，/|；;\n\s]+", str(req.get("location") or "")):
        add(piece)
    for scene in chapter_metadata.get("scenes") or []:
        if isinstance(scene, dict):
            add(scene.get("location"))
            for name in scene.get("characters") or []:
                add(name)

    suffixes = "宗院堂谷林城国祠灯令册榜牌门峰台殿楼阁府山河洲海荒漠镇村石木骨血魂砂丹阵符"
    for token in re.findall(rf"[\u4e00-\u9fff]{{2,18}}[{suffixes}]", original):
        terms.add(token)
    filtered = [term for term in terms if term in original and not term.isdigit()]
    filtered.sort(key=lambda x: (-len(x), x))
    return filtered[:80]


def compact_preferences(preferences: dict[str, Any], limit: int = 18) -> dict[str, Any]:
    keys = ("style_likes", "style_dislikes", "plot_preferences", "character_preferences", "revision_notes")
    result: dict[str, Any] = {}
    for key in keys:
        value = preferences.get(key)
        if isinstance(value, list):
            result[key] = [str(item) for item in value[:limit]]
    return result


def build_style_instruction(style: dict[str, Any]) -> str:
    parts: list[str] = []
    mapping = [
        ("narrative_person", "叙事视角"),
        ("sentence_style", "句式"),
        ("tone", "整体基调"),
        ("pacing", "节奏"),
        ("dialogue_density", "对白密度"),
        ("description_density", "描写密度"),
        ("dialogue_style", "对白风格"),
        ("reference_style_profile", "参考风格画像（只学习抽象技法，不复刻原文）"),
        ("prose_style_bible", "项目级文风圣经"),
        ("imitation_policy", "参考边界"),
    ]
    for key, label in mapping:
        value = style.get(key)
        if value:
            parts.append(f"{label}：\n{value}" if "\n" in str(value) else f"{label}：{value}")
    if style.get("fluency_rules"):
        parts.append("通顺度硬规则：\n" + "\n".join(f"- {item}" for item in style["fluency_rules"]))
    if style.get("rhythm_rules"):
        parts.append("句式节奏规则：\n" + "\n".join(f"- {item}" for item in style["rhythm_rules"]))
    if style.get("forbidden_style"):
        parts.append("禁用表达：\n" + "\n".join(f"- {item}" for item in style["forbidden_style"]))
    return "\n\n".join(parts) if parts else "无特殊风格要求"


def validate_polished(original: str, polished: str, terms: list[str] | None = None) -> None:
    original_len = len(original.strip())
    polished_len = len(polished.strip())
    if not polished.strip():
        raise ValueError("polished_text is empty")
    if original_len >= 1000 and polished_len < int(original_len * 0.78):
        raise ValueError(f"polished_text too short: original={original_len}, polished={polished_len}")
    if original_len >= 1000 and polished_len > int(original_len * 1.16):
        raise ValueError(f"polished_text too long: original={original_len}, polished={polished_len}")
    if "```" in polished[:20] or "polished_text" in polished[:80]:
        raise ValueError("polished_text appears to contain raw JSON/markdown wrapper")
    missing_terms = [term for term in (terms or []) if term in original and term not in polished]
    if missing_terms:
        raise ValueError(f"protected terms missing after polish: {missing_terms[:12]}")


def local_consistency_check(
    original: str,
    polished: str,
    terms: list[str],
    chapter_metadata: dict[str, Any],
) -> dict[str, Any]:
    missing_terms = [term for term in terms if term in original and term not in polished]
    req = chapter_metadata.get("chapter_request") if isinstance(chapter_metadata.get("chapter_request"), dict) else {}
    required_strings = []
    for key in ("required_events", "appearing_characters", "secrets_to_reveal", "foreshadowing_to_payoff"):
        for item in req.get(key) or []:
            if isinstance(item, str) and len(item) >= 2:
                required_strings.append(item)
    for key in ("next_chapter_hook", "summary"):
        item = chapter_metadata.get(key)
        if isinstance(item, str) and len(item) >= 2:
            required_strings.append(item)
    missing_required = [
        item for item in required_strings
        if item in original and item not in polished
    ][:12]
    return {
        "passed": not missing_terms and not missing_required,
        "missing_terms": missing_terms[:20],
        "missing_required": missing_required,
    }


def llm_consistency_check(
    llm: LLMClient,
    chapter: SourceChapter,
    original: str,
    polished: str,
    project_context: dict[str, Any],
    chapter_metadata: dict[str, Any],
    terms: list[str],
) -> dict[str, Any]:
    prompt = f"""你是小说润色一致性审稿 Agent。
请判断润色后正文是否严格保持原章剧情、世界观、角色知识边界和伏笔信息。

检查原则：
- 允许：句式变顺、段落节奏调整、对白更锋利、重复说明压缩。
- 禁止：新增/删除关键事件，改变事件顺序，改变角色决定，改变能力机制、境界、数字、地点、法器/物件名，泄露原章未揭示秘密，删除章末钩子。
- 若只是表达不同但事实一致，判 passed=true。

## 项目事实摘要
{json.dumps(project_context, ensure_ascii=False, indent=2)}

## 本章不可改事实
{json.dumps(chapter_metadata, ensure_ascii=False, indent=2)}

## 保护术语
{json.dumps(terms[:80], ensure_ascii=False)}

## 原正文
{original}

## 润色后正文
{polished}

请输出JSON：
```json
{{
  "passed": true,
  "risk_level": "低|中|高",
  "fact_drifts": ["具体漂移点"],
  "missing_facts": ["缺失事实"],
  "new_facts": ["新增事实"],
  "suggestion": "如果不通过，说明如何保守修正"
}}
```"""
    try:
        response = llm.chat_json(
            [
                {"role": "system", "content": "你是小说事实一致性审稿 Agent。只输出JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=4000,
            stream=True,
        )
    except Exception as exc:
        return {
            "passed": False,
            "risk_level": "高",
            "fact_drifts": [f"consistency_check_failed: {exc}"],
            "missing_facts": [],
            "new_facts": [],
            "suggestion": "一致性检查失败，保守处理为不通过。",
        }
    return response if isinstance(response, dict) else {"passed": False, "risk_level": "高", "fact_drifts": ["invalid check response"]}


def polish_chapter(
    llm: LLMClient,
    chapter: SourceChapter,
    style_instruction: str,
    preferences: dict[str, Any],
    project_context: dict[str, Any],
    chapter_metadata: dict[str, Any],
    terms: list[str],
    consistency_check: bool,
    retries: int,
    retry_sleep: int,
    max_tokens: int,
    temperature: float,
) -> tuple[str, dict[str, Any]]:
    prompt = f"""你是长篇商业修仙小说的全文润色编辑。

任务：润色第 {chapter.number} 章正文，只提升通顺度、节奏、对白锋口、画面清晰度和章节内部文气。

绝对禁止：
- 不改剧情事实、不改事件顺序、不新增关键事件、不删除必须信息。
- 不改变人物决定、人物关系、伏笔状态、秘密揭示边界。
- 不改变项目世界观、力量体系、术语名称、地名、人名、法器/物件名、数字和时间。
- 不让角色知道原章未知道的信息，不提前揭示隐藏秘密。
- 不照搬任何参考作品原文、专名、桥段、标志性句子或可识别表达。
- 不输出分析，不输出标题，不输出 Markdown 包裹，只在 JSON 字段里给完整正文。

## 写作风格要求
{style_instruction}

## 作者长期偏好摘要
{json.dumps(preferences, ensure_ascii=False, indent=2)}

## 项目世界观/角色事实摘要（不可违背）
{json.dumps(project_context, ensure_ascii=False, indent=2)}

## 本章不可改事实（必须保留）
{json.dumps(chapter_metadata, ensure_ascii=False, indent=2)}

## 必须尽量原样保留的术语/人名/地名/物件名
{json.dumps(terms[:80], ensure_ascii=False)}

## 本章标题
{chapter.heading}

## 原正文
{chapter.body}

请输出 JSON：
```json
{{
  "polished_text": "润色后的完整正文，不含章节标题",
  "changed_summary": "100字内说明主要润色了什么",
  "style_notes": ["最多5条"],
  "risk_level": "低|中|高"
}}
```"""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = llm.chat_json(
                [
                    {"role": "system", "content": "你是小说全文润色编辑。只输出JSON；必须保持剧情事实不变。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            if not isinstance(response, dict):
                raise ValueError(f"non-dict response: {type(response).__name__}")
            polished = str(response.get("polished_text") or "").strip()
            validate_polished(chapter.body, polished, terms)
            local_check = local_consistency_check(chapter.body, polished, terms, chapter_metadata)
            response["local_consistency_check"] = local_check
            if not local_check.get("passed"):
                raise ValueError(f"local consistency failed: {local_check}")
            if consistency_check:
                llm_check = llm_consistency_check(
                    llm=llm,
                    chapter=chapter,
                    original=chapter.body,
                    polished=polished,
                    project_context=project_context,
                    chapter_metadata=chapter_metadata,
                    terms=terms,
                )
                response["llm_consistency_check"] = llm_check
                passed = bool(llm_check.get("passed"))
                risk = str(llm_check.get("risk_level") or "高")
                if not passed or risk == "高":
                    raise ValueError(f"LLM consistency failed: {llm_check}")
            return polished, response
        except Exception as exc:  # noqa: BLE001 - long-running batch should retry any model/JSON issue
            last_error = exc
            print(f"{now_iso()} chapter={chapter.number} polish attempt={attempt}/{retries} failed: {exc}", flush=True)
            if attempt < retries:
                time.sleep(retry_sleep)
    raise RuntimeError(f"chapter {chapter.number} polish failed after {retries} retries: {last_error}")


def append_polished_chapter(
    output_path: Path,
    gap: str,
    chapter: SourceChapter,
    polished_text: str,
    meta: dict[str, Any],
) -> bool:
    # Re-check immediately before append. This prevents duplicate chapter blocks
    # if an older process completes while a newer retry is still waiting on LLM.
    if chapter.number in completed_chapters(output_path):
        return False
    block = (
        f"{gap}"
        f"\n<!-- fateloom-polished-chapter:{chapter.number} begin source_attrs=\"{chapter.attrs.replace('\"', '&quot;')}\" polished_at={now_iso()} -->\n"
        f"{chapter.heading}\n\n"
        f"{polished_text.strip()}\n\n"
        f"<!-- polish-summary: {str(meta.get('changed_summary') or '').replace('--', '—')} -->\n"
        f"<!-- fateloom-polished-chapter:{chapter.number} end -->\n"
    )
    with output_path.open("a", encoding="utf-8") as f:
        f.write(block)
    return True


def run(args: argparse.Namespace) -> int:
    source_path = Path(args.source)
    output_path = Path(args.output)
    progress_path = Path(args.progress)
    lock_path = Path(args.lock) if args.lock else progress_path.with_suffix(progress_path.suffix + ".lock")
    run_lock = RunLock(lock_path)
    if not args.dry_run:
        run_lock.acquire()
    try:
        return _run_locked(args, source_path, output_path, progress_path)
    finally:
        run_lock.release()


def _run_locked(args: argparse.Namespace, source_path: Path, output_path: Path, progress_path: Path) -> int:
    source_hash_before = sha256_file(source_path)
    source_text = source_path.read_text(encoding="utf-8", errors="replace")
    chapters = parse_source_chapters(source_text)
    selected = [ch for ch in chapters if args.start <= ch.number <= args.end]

    if args.dry_run:
        print(json.dumps({
            "source": str(source_path),
            "output": str(output_path),
            "source_sha256": source_hash_before,
            "chapters_total": len(chapters),
            "selected_total": len(selected),
            "first_selected": selected[0].number if selected else None,
            "last_selected": selected[-1].number if selected else None,
            "existing_output_completed": sorted(completed_chapters(output_path)),
        }, ensure_ascii=False, indent=2))
        return 0

    project, style, preferences_raw = load_project_style(args.project_id)
    style_instruction = build_style_instruction(style)
    preferences = compact_preferences(preferences_raw, limit=args.preference_limit)

    prepare_output(output_path, source_path, args.project_id, source_hash_before)

    done = completed_chapters(output_path)
    llm = LLMClient(
        api_key=Config.LLM_API_KEY,
        base_url=Config.LLM_BASE_URL,
        model=Config.LLM_MODEL_NAME,
    )

    state: dict[str, Any] = {
        "project_id": args.project_id,
        "project_name": project.get("name") or project.get("title"),
        "source": str(source_path),
        "output": str(output_path),
        "source_sha256": source_hash_before,
        "started_at": now_iso(),
        "updated_at": now_iso(),
        "start": args.start,
        "end": args.end,
        "chapters_total": len(chapters),
        "selected_total": len(selected),
        "model": Config.LLM_MODEL_NAME,
        "completed": sorted(done),
        "current": None,
        "status": "running",
    }
    write_json(progress_path, state)

    prev_end = 0
    processed_any = False
    for chapter in chapters:
        if chapter.number < args.start or chapter.number > args.end:
            prev_end = chapter.end
            continue

        gap = source_text[prev_end:chapter.start]
        gap = normalize_gap(gap, initial=(prev_end == 0))
        prev_end = chapter.end

        if chapter.number in done:
            continue

        chapter_metadata = load_chapter_metadata(chapter)
        project_context = build_project_fact_context(project, chapter_metadata)
        terms = protected_terms(project_context, chapter_metadata, chapter.body)

        state["current"] = chapter.number
        state["current_chapter_id"] = chapter_metadata.get("chapter_id")
        state["current_mode"] = "conservative_consistency_v2"
        state["updated_at"] = now_iso()
        write_json(progress_path, state)
        print(f"{now_iso()} polishing chapter={chapter.number} len={len(chapter.body)}", flush=True)

        try:
            polished_text, meta = polish_chapter(
                llm=llm,
                chapter=chapter,
                style_instruction=style_instruction,
                preferences=preferences,
                project_context=project_context,
                chapter_metadata=chapter_metadata,
                terms=terms,
                consistency_check=args.consistency_check,
                retries=args.retries,
                retry_sleep=args.retry_sleep,
                max_tokens=args.max_tokens,
                temperature=args.temperature,
            )
        except Exception as exc:
            if not args.fallback_original_on_fail:
                raise
            polished_text = chapter.body
            meta = {
                "polished_text": polished_text,
                "changed_summary": f"v2一致性护栏触发，保留原文: {exc}",
                "style_notes": ["一致性风险高，未应用润色"],
                "risk_level": "高",
                "applied": False,
                "fallback_reason": str(exc),
                "local_consistency_check": local_consistency_check(chapter.body, polished_text, terms, chapter_metadata),
            }
            print(f"{now_iso()} fallback_original chapter={chapter.number} reason={exc}", flush=True)

        appended = append_polished_chapter(output_path, gap, chapter, polished_text, meta)
        if appended:
            done.add(chapter.number)
            processed_any = True
        else:
            done = completed_chapters(output_path)

        state["completed"] = sorted(done)
        state["last_completed"] = chapter.number
        state["last_completed_at"] = now_iso()
        state["last_lengths"] = {
            "original": len(chapter.body),
            "polished": len(polished_text),
        }
        state["last_risk_level"] = meta.get("risk_level")
        state["last_consistency"] = {
            "local": meta.get("local_consistency_check"),
            "llm": meta.get("llm_consistency_check"),
            "fallback": meta.get("fallback_reason", ""),
        }
        state["updated_at"] = now_iso()
        write_json(progress_path, state)
        action = "completed" if appended else "skipped_already_completed"
        print(f"{now_iso()} {action} chapter={chapter.number} original={len(chapter.body)} polished={len(polished_text)}", flush=True)
        if args.sleep_between_chapters > 0:
            time.sleep(args.sleep_between_chapters)

    source_hash_after = sha256_file(source_path)
    if source_hash_after != source_hash_before:
        raise RuntimeError("source file hash changed during polishing; source may have been edited externally")

    state["status"] = "completed" if processed_any or len(done) >= len(selected) else "noop"
    state["source_sha256_after"] = source_hash_after
    state["updated_at"] = now_iso()
    state["current"] = None
    write_json(progress_path, state)
    print(f"{now_iso()} polish run finished status={state['status']} completed={len(done)}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", default="novel_hq_73005d54ba1b")
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--progress", default="scripts/runtime/daily_half_force_hq_fulltext_polish.progress.json")
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=999999)
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--temperature", type=float, default=0.3)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--retry-sleep", type=int, default=90)
    parser.add_argument("--sleep-between-chapters", type=int, default=2)
    parser.add_argument("--preference-limit", type=int, default=18)
    parser.add_argument("--consistency-check", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--fallback-original-on-fail", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--lock", default="")
    parser.add_argument("--dry-run", action="store_true")
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
