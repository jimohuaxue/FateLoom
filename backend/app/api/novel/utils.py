"""
小说引擎API路由
提供小说项目管理、角色生成、章节生成、叙事状态更新等接口
"""

import os
import json
import traceback
import threading
import difflib
from datetime import datetime
from flask import request, jsonify, send_file, current_app

from .. import novel_bp

from ...config import Config
from ...models.novel_project import NovelProjectManager, NovelProjectStatus
from ...models.chapter import ChapterManager, ChapterStatus
from ...repositories import ChapterRepository, CheckpointRepository, NovelProjectRepository, TimelineRepository
from ...models.task import TaskManager, TaskStatus
from ...services.ontology_generator import OntologyGenerator
from ...services.graph_builder import GraphBuilderService
from ...services.text_processor import TextProcessor
from ...utils.atomic_io import atomic_write_json, atomic_write_text
from ...utils.file_parser import FileParser
from ...utils.logger import get_logger
from ...utils.locale import t, get_locale, set_locale
from ...utils.llm_client import LLMClient

logger = get_logger('fateloom.api.novel')

project_repo = NovelProjectRepository()
chapter_repo = ChapterRepository()
checkpoint_repo = CheckpointRepository()
timeline_repo = TimelineRepository()


def _checkpoint_root(project_id: str) -> str:
    """获取项目 checkpoint 根目录的绝对路径。"""
    return os.path.realpath(
        os.path.join(NovelProjectManager._get_state_dir(project_id), 'checkpoints')
    )


def _resolve_checkpoint_path(path: str, checkpoint_root: str) -> str | None:
    """将 checkpoint 内文件路径解析为绝对路径，并限制在 checkpoint 根目录内。"""
    if not path:
        return None

    candidate = path if os.path.isabs(path) else os.path.join(checkpoint_root, path)
    candidate_abs = os.path.realpath(candidate)
    root_abs = os.path.realpath(checkpoint_root)

    try:
        if os.path.commonpath([root_abs, candidate_abs]) != root_abs:
            return None
    except ValueError:
        return None

    return candidate_abs


def _normalize_checkpoint_id(checkpoint_id: str) -> str | None:
    """规范化前端传入的 checkpoint id，禁止路径片段。"""
    raw = str(checkpoint_id or '').strip()
    if not raw or '/' in raw or '\\' in raw:
        return None
    if raw.endswith('.json'):
        raw = raw[:-5]
    if not raw.startswith('manifest_'):
        raw = f'manifest_{raw}'

    allowed = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-')
    if any(char not in allowed for char in raw):
        return None
    return raw


def _checkpoint_id_from_path(path: str | None) -> str:
    """从 manifest 路径提取稳定 checkpoint id。"""
    if not path:
        return ''
    return os.path.splitext(os.path.basename(path))[0]


def _state_version_id(version: str | None) -> str:
    """规范化 state version 名称，仅允许 before/after/current。"""
    raw = str(version or '').strip().lower()
    return raw if raw in {'before', 'after', 'current'} else ''


def _state_label_for_diff(checkpoint_id: str, version: str) -> str:
    return f"{checkpoint_id}/{version}"


def _load_json_file(path: str) -> dict:
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def _json_diff(left: dict, right: dict, left_label: str = 'left', right_label: str = 'right') -> str:
    """生成两个 JSON 状态之间的 unified diff。"""
    left_text = json.dumps(left or {}, ensure_ascii=False, indent=2, sort_keys=True)
    right_text = json.dumps(right or {}, ensure_ascii=False, indent=2, sort_keys=True)
    return ''.join(difflib.unified_diff(
        left_text.splitlines(keepends=True),
        right_text.splitlines(keepends=True),
        fromfile=left_label,
        tofile=right_label,
    ))


def _json_text_diff(left, right, left_label: str = 'left', right_label: str = 'right') -> str:
    """生成任意 JSON 值的 unified diff。"""
    left_text = json.dumps(left if left is not None else [], ensure_ascii=False, indent=2, sort_keys=True)
    right_text = json.dumps(right if right is not None else [], ensure_ascii=False, indent=2, sort_keys=True)
    return ''.join(difflib.unified_diff(
        left_text.splitlines(keepends=True),
        right_text.splitlines(keepends=True),
        fromfile=left_label,
        tofile=right_label,
    ))


def _diff_stats(diff_text: str) -> dict:
    additions = 0
    deletions = 0
    hunks = 0
    for line in diff_text.splitlines():
        if line.startswith('@@'):
            hunks += 1
        elif line.startswith('+') and not line.startswith('+++'):
            additions += 1
        elif line.startswith('-') and not line.startswith('---'):
            deletions += 1
    return {"additions": additions, "deletions": deletions, "hunks": hunks}


def _read_checkpoint_state(project_id: str, checkpoint_id: str, version: str) -> tuple[str, dict, dict, str] | tuple[None, None, None, None]:
    """读取 checkpoint 的 before/after 状态，或项目当前状态。"""
    normalized_version = _state_version_id(version)
    if not normalized_version:
        return None, None, None, None

    if normalized_version == 'current':
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return None, None, None, None
        return 'current', {"project_id": project_id, "chapter_id": "current", "merge_strategy": "current"}, project.get('narrative_state', {}) or {}, 'current'

    normalized_id, manifest, manifest_path = _load_checkpoint_manifest(project_id, checkpoint_id)
    if not normalized_id or not manifest:
        return normalized_id, manifest, None, manifest_path

    state_ref = manifest.get(normalized_version, '')
    state_path = _resolve_checkpoint_path(state_ref, _checkpoint_root(project_id))
    if not state_path or not os.path.exists(state_path):
        return normalized_id, manifest, None, state_path

    return normalized_id, manifest, _load_json_file(state_path), state_path


def _state_size_summary(state: dict) -> dict:
    """返回叙事状态规模摘要，供总览页快速判断状态变化。"""
    state = state or {}
    return {
        "character_states": len(state.get('character_states') or []),
        "relationships": len(state.get('relationships') or {}),
        "foreshadowing": len(state.get('foreshadowing') or []),
        "timeline": len(state.get('timeline') or []),
        "reader_known_facts": len(state.get('reader_known_facts') or []),
        "world_state_keys": len(state.get('world_state') or {}),
    }


def _resolve_chapter_title(chapter_id: str) -> str:
    if not chapter_id or str(chapter_id).endswith('_rollback'):
        chapter_id = str(chapter_id or '').removesuffix('_rollback')
    chapter = ChapterManager.get_chapter(chapter_id) if chapter_id else None
    return chapter.get('title') or chapter.get('summary') or '' if chapter else ''


def _is_manifest_for_chapter(manifest: dict, chapter_id: str) -> bool:
    """确认 manifest 属于当前章节或该章节生成的回滚 checkpoint。"""
    manifest_chapter_id = str(manifest.get('chapter_id') or '')
    return manifest_chapter_id == chapter_id or manifest_chapter_id.startswith(f'{chapter_id}_rollback')


def _load_checkpoint_manifest(project_id: str, checkpoint_id: str) -> tuple[str, dict, str] | tuple[None, None, None]:
    """按安全 checkpoint id 读取 manifest。"""
    normalized_id = _normalize_checkpoint_id(checkpoint_id)
    if not normalized_id:
        return None, None, None

    root = _checkpoint_root(project_id)
    manifest_path = _resolve_checkpoint_path(f'{normalized_id}.json', root)
    if not manifest_path or not os.path.exists(manifest_path):
        return normalized_id, None, manifest_path

    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)

    return normalized_id, manifest, manifest_path


def _checkpoint_summary(manifest: dict, manifest_path: str, chapter: dict | None = None) -> dict:
    """生成前端历史列表/总览页需要的 checkpoint 摘要。"""
    checkpoint_id = _checkpoint_id_from_path(manifest_path)
    current_id = ''
    if chapter:
        current_id = _checkpoint_id_from_path(
            (chapter.get('narrative_state_checkpoint') or {}).get('manifest')
        )
    manifest_chapter_id = manifest.get('chapter_id', '')
    summary = {
        "checkpoint_id": checkpoint_id,
        "manifest_file": os.path.basename(manifest_path),
        "chapter_id": manifest_chapter_id,
        "source_chapter_id": str(manifest_chapter_id).removesuffix('_rollback'),
        "chapter_title": _resolve_chapter_title(str(manifest_chapter_id)),
        "project_id": manifest.get('project_id'),
        "created_at": manifest.get('created_at', ''),
        "merge_strategy": manifest.get('merge_strategy', ''),
        "is_rollback": str(manifest_chapter_id).endswith('_rollback') or manifest.get('merge_strategy') == 'rollback',
        "is_current": bool(current_id and checkpoint_id == current_id),
        "files": {
            "before": manifest.get('before', ''),
            "update": manifest.get('update', ''),
            "after": manifest.get('after', ''),
            "diff": manifest.get('diff', ''),
        },
    }

    diff_path = _resolve_checkpoint_path(manifest.get('diff', ''), _checkpoint_root(manifest.get('project_id', '')))
    if diff_path and os.path.exists(diff_path):
        try:
            with open(diff_path, 'r', encoding='utf-8') as f:
                summary["diff_stats"] = _diff_stats(f.read())
        except Exception:
            summary["diff_stats"] = {"additions": 0, "deletions": 0, "hunks": 0}
    else:
        summary["diff_stats"] = {"additions": 0, "deletions": 0, "hunks": 0}

    after_path = _resolve_checkpoint_path(manifest.get('after', ''), _checkpoint_root(manifest.get('project_id', '')))
    if after_path and os.path.exists(after_path):
        try:
            summary["after_summary"] = _state_size_summary(_load_json_file(after_path))
        except Exception:
            summary["after_summary"] = _state_size_summary({})
    return summary


def _list_project_checkpoint_summaries(project_id: str, current_checkpoint_id: str = '') -> list[dict]:
    """扫描项目级 checkpoint manifest，返回倒序摘要。"""
    checkpoint_root = _checkpoint_root(project_id)
    checkpoint_history = []
    if not os.path.isdir(checkpoint_root):
        return checkpoint_history

    for entry in os.scandir(checkpoint_root):
        if not entry.is_file(follow_symlinks=False):
            continue
        if not entry.name.startswith('manifest_') or not entry.name.endswith('.json'):
            continue
        try:
            manifest = _load_json_file(entry.path)
        except Exception:
            continue
        if manifest.get('project_id') != project_id:
            continue
        summary = _checkpoint_summary(manifest, entry.path)
        summary['is_current'] = bool(current_checkpoint_id and summary['checkpoint_id'] == current_checkpoint_id)
        checkpoint_history.append(summary)

    checkpoint_history.sort(
        key=lambda item: (item.get('created_at', ''), item.get('checkpoint_id', '')),
        reverse=True,
    )
    return checkpoint_history


def _character_review_root(project_id: str) -> str:
    """获取角色卡复核历史目录。"""
    return os.path.realpath(
        os.path.join(NovelProjectManager._get_state_dir(project_id), 'character_reviews')
    )


def _normalize_character_review_id(review_id: str) -> str | None:
    """规范化角色卡复核 id，禁止路径片段。"""
    raw = str(review_id or '').strip()
    if not raw or '/' in raw or '\\' in raw:
        return None
    if raw.endswith('.json'):
        raw = raw[:-5]
    if not raw.startswith('review_'):
        raw = f'review_{raw}'

    allowed = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-')
    if any(char not in allowed for char in raw):
        return None
    return raw


def _character_review_id_from_path(path: str | None) -> str:
    if not path:
        return ''
    return os.path.splitext(os.path.basename(path))[0]


def _resolve_character_review_path(path: str, root: str) -> str | None:
    """将角色复核历史文件路径解析到安全根目录内。"""
    if not path:
        return None

    candidate = path if os.path.isabs(path) else os.path.join(root, path)
    candidate_abs = os.path.realpath(candidate)
    root_abs = os.path.realpath(root)

    try:
        if os.path.commonpath([root_abs, candidate_abs]) != root_abs:
            return None
    except ValueError:
        return None

    return candidate_abs


def _read_json_value(path: str):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def _character_names(characters) -> list[str]:
    names = []
    for index, character in enumerate(characters or [], 1):
        if isinstance(character, dict):
            names.append(str(character.get('name') or character.get('character_name') or f'Character {index}'))
        else:
            names.append(f'Character {index}')
    return names


def _save_character_review_checkpoint(
    project_id: str,
    before_characters: list,
    after_characters: list,
    reason: str = '',
    operation: str = 'manual_review',
) -> dict:
    """保存角色卡复核历史，用于 diff 与 rollback。"""
    root = _character_review_root(project_id)
    os.makedirs(root, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    review_id = f"review_{timestamp}"
    before_path = os.path.join(root, f"characters_before_{timestamp}.json")
    after_path = os.path.join(root, f"characters_after_{timestamp}.json")
    diff_path = os.path.join(root, f"characters_diff_{timestamp}.patch")
    manifest_path = os.path.join(root, f"{review_id}.json")

    before_payload = before_characters if isinstance(before_characters, list) else []
    after_payload = after_characters if isinstance(after_characters, list) else []

    atomic_write_json(before_path, before_payload)
    atomic_write_json(after_path, after_payload)

    diff_content = _json_text_diff(before_payload, after_payload, f"before/{project_id}/characters", f"after/{project_id}/characters")
    atomic_write_text(diff_path, diff_content)

    manifest = {
        "project_id": project_id,
        "review_id": review_id,
        "created_at": datetime.now().isoformat(),
        "operation": operation,
        "reason": reason or '',
        "before": os.path.relpath(before_path, root),
        "after": os.path.relpath(after_path, root),
        "diff": os.path.relpath(diff_path, root),
        "before_count": len(before_payload),
        "after_count": len(after_payload),
        "before_names": _character_names(before_payload)[:20],
        "after_names": _character_names(after_payload)[:20],
        "diff_stats": _diff_stats(diff_content),
    }
    atomic_write_json(manifest_path, manifest)
    return manifest


def _load_character_review_manifest(project_id: str, review_id: str) -> tuple[str, dict, str] | tuple[None, None, None]:
    normalized_id = _normalize_character_review_id(review_id)
    if not normalized_id:
        return None, None, None

    root = _character_review_root(project_id)
    manifest_path = _resolve_character_review_path(f'{normalized_id}.json', root)
    if not manifest_path or not os.path.exists(manifest_path):
        return normalized_id, None, manifest_path

    manifest = _load_json_file(manifest_path)
    return normalized_id, manifest, manifest_path


def _character_review_summary(manifest: dict, manifest_path: str) -> dict:
    review_id = manifest.get('review_id') or _character_review_id_from_path(manifest_path)
    return {
        "review_id": review_id,
        "manifest_file": os.path.basename(manifest_path),
        "project_id": manifest.get('project_id', ''),
        "created_at": manifest.get('created_at', ''),
        "operation": manifest.get('operation', ''),
        "reason": manifest.get('reason', ''),
        "before_count": manifest.get('before_count', 0),
        "after_count": manifest.get('after_count', 0),
        "before_names": manifest.get('before_names', []),
        "after_names": manifest.get('after_names', []),
        "diff_stats": manifest.get('diff_stats') or {"additions": 0, "deletions": 0, "hunks": 0},
        "files": {
            "before": manifest.get('before', ''),
            "after": manifest.get('after', ''),
            "diff": manifest.get('diff', ''),
        },
    }


def _list_character_review_summaries(project_id: str) -> list[dict]:
    root = _character_review_root(project_id)
    reviews = []
    if not os.path.isdir(root):
        return reviews

    for entry in os.scandir(root):
        if not entry.is_file(follow_symlinks=False):
            continue
        if not entry.name.startswith('review_') or not entry.name.endswith('.json'):
            continue
        try:
            manifest = _load_json_file(entry.path)
        except Exception:
            continue
        if manifest.get('project_id') != project_id:
            continue
        reviews.append(_character_review_summary(manifest, entry.path))

    reviews.sort(
        key=lambda item: (item.get('created_at', ''), item.get('review_id', '')),
        reverse=True,
    )
    return reviews


def _chapter_state_snapshot(chapter: dict) -> dict:
    """提取章节最终可用于连续性分析的叙事状态。"""
    if not chapter:
        return {}
    return chapter.get('confirmed_narrative_state') or chapter.get('narrative_state_update') or {}


def _chapter_state_summary(chapter: dict) -> dict:
    return _state_size_summary(_chapter_state_snapshot(chapter))


def _normalize_timeline_events(value) -> list:
    """把章节/写回里的 timeline 统一成事件列表。"""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                return [parsed]
        except Exception:
            return [line.strip() for line in value.split('\n') if line.strip()]
    if isinstance(value, dict):
        return [value]
    return []


def _latest_completed_chapter(project_id: str) -> dict | None:
    """获取最近一章，用于下一章推荐卡。"""
    chapters = [
        chapter for chapter in ChapterManager.list_chapters(project_id)
        if chapter.get('status') == ChapterStatus.COMPLETED.value
    ]
    if not chapters:
        return None
    chapters.sort(key=lambda item: (item.get('chapter_number') or 0, item.get('updated_at', '')))
    return chapters[-1]


def _build_next_chapter_recommendation(project: dict) -> dict:
    """生成下一章推荐卡：优先 LLM 创造性推荐，失败时规则兜底。"""
    project_id = project.get('project_id', '')
    next_number = _next_chapter_number(project_id)
    latest = _latest_completed_chapter(project_id)
    narrative_state = project.get('narrative_state', {}) or {}
    pending_foreshadowing = [
        item for item in narrative_state.get('foreshadowing', []) or []
        if isinstance(item, dict) and item.get('status') not in {'paid_off', 'abandoned'}
    ][:5]
    character_states = narrative_state.get('character_states', []) or []
    active_characters = [
        item.get('name') for item in character_states
        if isinstance(item, dict) and item.get('name')
    ][:5]

    hook = latest.get('next_chapter_hook', '') if latest else ''
    summary = latest.get('summary', '') if latest else ''
    recommendation = {
        "project_id": project_id,
        "chapter_number": next_number,
        "based_on_chapter": latest.get('chapter_id') if latest else None,
        "based_on_chapter_number": latest.get('chapter_number') if latest else None,
        "title_hint": f"第{next_number}章",
        "chapter_goal": [],
        "required_events": [],
        "appearing_characters": active_characters,
        "location": "",
        "emotional_target": "",
        "conflict_type": "",
        "secrets_to_reveal": [],
        "secrets_to_hide": [],
        "foreshadowing_to_add": [],
        "foreshadowing_to_payoff": [],
        "ending_hook": "",
        "reason": "",
    }

    if latest:
        recommendation["chapter_goal"].append(
            f"承接第{latest.get('chapter_number')}章：{summary[:80] or hook or '继续推进上一章事件'}"
        )
        if hook:
            recommendation["required_events"].append(f"回应上一章钩子：{hook}")
            recommendation["ending_hook"] = f"在解决「{hook[:40]}」后留下新的选择或危机"
        recommendation["reason"] = "基于最近章节摘要、下一章钩子、未回收伏笔和当前角色状态自动生成。"
    else:
        recommendation["chapter_goal"].append("建立开篇冲突、主角目标和读者钩子")
        recommendation["required_events"].append(project.get('core_hook') or "呈现核心卖点")
        recommendation["reason"] = "当前还没有已完成章节，因此推荐先完成开篇建构。"

    if pending_foreshadowing:
        recommendation["foreshadowing_to_payoff"] = [
            item.get('id') or item.get('content') or item.get('description')
            for item in pending_foreshadowing
            if item.get('id') or item.get('content') or item.get('description')
        ][:3]

    if not recommendation["appearing_characters"]:
        recommendation["appearing_characters"] = [
            item.get('name') for item in (project.get('characters') or [])[:4] if isinstance(item, dict) and item.get('name')
        ]

    try:
        from . import _compat_llm_client_class
        llm_client_class = _compat_llm_client_class()
        llm = llm_client_class(
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            model=Config.LLM_MODEL_NAME,
        )
        prompt = f"""你是小说下一章推荐 Agent。
请根据项目当前状态，生成更具创造性的下一章推荐卡。重点不是机械延续，而是提供一个“既合理又有新鲜感”的章节推进方案。

## 小说项目
{json.dumps({
    "name": project.get('name', ''),
    "genre": project.get('genre', ''),
    "core_hook": project.get('core_hook', ''),
    "theme": project.get('theme', ''),
    "audience": project.get('audience', ''),
    "style": project.get('style', {}),
    "author_preferences": project.get('author_preferences', {}),
}, ensure_ascii=False, indent=2)}

## 最近章节
{json.dumps(latest or {}, ensure_ascii=False, indent=2)}

## 当前叙事状态
{json.dumps(narrative_state, ensure_ascii=False, indent=2)}

## 当前规则推荐基线
{json.dumps(recommendation, ensure_ascii=False, indent=2)}

请输出 JSON，字段与下列一致：
```json
{{
  "project_id": "{project_id}",
  "chapter_number": {next_number},
  "based_on_chapter": "上一章 chapter_id",
  "based_on_chapter_number": 2,
  "title_hint": "章节标题或标题风格提示",
  "chapter_goal": ["目标1", "目标2"],
  "required_events": ["必须发生的事件"],
  "appearing_characters": ["角色A", "角色B"],
  "location": "主要地点",
  "emotional_target": "情绪目标",
  "conflict_type": "冲突类型",
  "secrets_to_reveal": ["可揭示内容"],
  "secrets_to_hide": ["需隐藏内容"],
  "foreshadowing_to_add": ["新伏笔"],
  "foreshadowing_to_payoff": ["要回收的伏笔"],
  "ending_hook": "章末钩子",
  "reason": "为什么这样推荐",
  "creative_angle": "创造性角度说明"
}}
```"""
        llm_result = llm.chat_json([
            {"role": "system", "content": "你是小说策划编辑，只输出 JSON。强调创造性、连续性与章末钩子。"},
            {"role": "user", "content": prompt},
        ])
        if isinstance(llm_result, dict):
            merged = dict(recommendation)
            for key in (
                "title_hint", "chapter_goal", "required_events", "appearing_characters",
                "location", "emotional_target", "conflict_type", "secrets_to_reveal",
                "secrets_to_hide", "foreshadowing_to_add", "foreshadowing_to_payoff",
                "ending_hook", "reason",
            ):
                value = llm_result.get(key)
                if value:
                    merged[key] = value
            merged["creative_angle"] = llm_result.get("creative_angle", "")
            merged["recommendation_source"] = "llm"
            merged["reason"] = merged.get("reason") or "LLM based recommendation"
            return merged
    except Exception as e:
        logger.warning(f"下一章推荐 LLM 失败，回退规则推荐: {e}")

    recommendation["recommendation_source"] = "rules_fallback"
    return recommendation


def _next_chapter_number(project_id: str) -> int:
    """返回继续生成时应使用的下一章编号。"""
    chapters = ChapterManager.list_chapters(project_id)
    existing_numbers = []
    for chapter in chapters:
        try:
            existing_numbers.append(int(chapter.get('chapter_number') or 0))
        except (TypeError, ValueError):
            continue
    return (max(existing_numbers) if existing_numbers else 0) + 1


def _normalize_generation_chapter_number(
    project_id: str,
    requested_number: int | str | None,
    allow_existing_chapter_number: bool = False,
) -> int:
    """
    规范化章节生成编号。

    默认生成入口用于“继续写下一章”，所以当前端误传已有章节号时，后端
    自动推进到 max(existing)+1，避免反复生成第一章。若以后要显式重写
    某章，可传 allow_existing_chapter_number=true。
    """
    next_number = _next_chapter_number(project_id)
    if requested_number is None or requested_number == '':
        return next_number

    try:
        chapter_number = int(requested_number)
    except (TypeError, ValueError):
        return next_number

    if chapter_number < 1:
        return next_number
    if not allow_existing_chapter_number and chapter_number < next_number:
        return next_number
    return chapter_number


def _chapter_batch_issues(chapters: list[dict]) -> dict:
    """对连续章节做轻量一致性校验，适合批量生成后的快速验收。"""
    ordered = sorted(chapters or [], key=lambda item: (item.get('chapter_number', 0), item.get('chapter_id', '')))
    reports: list[dict] = []
    issues: list[dict] = []
    seen_numbers: set[int] = set()
    seen_titles: dict[str, str] = {}
    previous_summary = None
    previous_number = None
    previous_state = None
    total_penalty = 0
    pending_writebacks = 0

    def add_issue(level: str, code: str, message: str, chapter_id: str = '', chapter_number: int | None = None):
        nonlocal total_penalty
        penalty = {'low': 5, 'medium': 10, 'high': 20}.get(level, 5)
        total_penalty += penalty
        issues.append({
            'level': level,
            'code': code,
            'message': message,
            'chapter_id': chapter_id,
            'chapter_number': chapter_number,
        })

    for chapter in ordered:
        chapter_id = chapter.get('chapter_id', '')
        chapter_number = chapter.get('chapter_number', 0) or 0
        title = str(chapter.get('title') or '').strip()
        summary = str(chapter.get('summary') or '').strip()
        draft_text = str(chapter.get('draft_text') or '').strip()
        state = _chapter_state_snapshot(chapter)
        state_summary = _chapter_state_summary(chapter)
        chapter_issues = []

        if chapter_number in seen_numbers:
            msg = f'章节号重复: {chapter_number}'
            add_issue('high', 'duplicate_chapter_number', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)
        seen_numbers.add(chapter_number)

        if previous_number is not None and chapter_number != previous_number + 1:
            msg = f'章节顺序不连续: {previous_number} -> {chapter_number}'
            add_issue('high', 'chapter_gap', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if title:
            if title in seen_titles and seen_titles[title] != chapter_id:
                msg = f'章节标题重复: {title}'
                add_issue('medium', 'duplicate_title', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)
            seen_titles[title] = chapter_id
        else:
            msg = '缺少章节标题'
            add_issue('medium', 'missing_title', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if not summary:
            msg = '缺少章节摘要'
            add_issue('medium', 'missing_summary', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if not draft_text:
            msg = '缺少正文草案'
            add_issue('high', 'missing_draft_text', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if chapter.get('narrative_state_update') and not chapter.get('narrative_state_confirmed'):
            msg = '存在未确认的叙事状态写回'
            add_issue('medium', 'pending_writeback', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)
            pending_writebacks += 1

        word_count = int(chapter.get('word_count') or 0)
        if word_count and draft_text:
            draft_len = len(draft_text)
            if draft_len < max(200, int(word_count * 0.55)):
                msg = f'正文长度明显低于目标字数: {draft_len}/{word_count}'
                add_issue('medium', 'word_count_drift', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)

        if previous_summary:
            if state_summary.get('timeline', 0) < max(0, previous_summary.get('timeline', 0) - 1):
                msg = '时间线规模突然收缩，可能存在回退或丢失'
                add_issue('low', 'timeline_regression', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)
            if state_summary.get('character_states', 0) == 0 and previous_summary.get('character_states', 0) > 0:
                msg = '角色状态在连续章节中被清空'
                add_issue('medium', 'character_state_reset', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)
            if state_summary.get('foreshadowing', 0) > 0 and previous_summary.get('foreshadowing', 0) > 0:
                prev_fs = previous_state.get('foreshadowing', []) if isinstance(previous_state, dict) else []
                cur_fs = state.get('foreshadowing', []) if isinstance(state, dict) else []
                prev_ids = {str(item.get('id') or item.get('content') or '') for item in prev_fs if isinstance(item, dict)}
                cur_ids = {str(item.get('id') or item.get('content') or '') for item in cur_fs if isinstance(item, dict)}
                stuck = sorted(prev_ids & cur_ids)
                if stuck:
                    msg = f'伏笔持续未推进: {"、".join(stuck[:3])}'
                    add_issue('low', 'foreshadowing_stuck', msg, chapter_id, chapter_number)
                    chapter_issues.append(msg)

        reports.append({
            'chapter_id': chapter_id,
            'chapter_number': chapter_number,
            'title': title,
            'status': chapter.get('status', ''),
            'word_count': word_count,
            'scenes_count': len(chapter.get('scenes') or []),
            'state_summary': state_summary,
            'narrative_state_confirmed': bool(chapter.get('narrative_state_confirmed')),
            'issues': chapter_issues,
        })

        previous_summary = state_summary
        previous_number = chapter_number
        previous_state = state

    if len(ordered) > 1 and pending_writebacks:
        add_issue('medium', 'batch_pending_writebacks', f'批量章节中有 {pending_writebacks} 个待确认写回状态', ordered[-1].get('chapter_id', ''), ordered[-1].get('chapter_number', 0))

    continuity_score = max(0, 100 - total_penalty)
    status = 'pass' if not issues else ('warning' if continuity_score >= 70 else 'fail')
    return {
        'chapters': reports,
        'issues': issues,
        'continuity_score': continuity_score,
        'status': status,
        'summary': {
            'total_chapters': len(reports),
            'issue_count': len(issues),
            'pending_writebacks': pending_writebacks,
        }
    }
