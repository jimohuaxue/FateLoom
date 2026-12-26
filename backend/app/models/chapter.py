"""
章节生成结果数据模型

章节是小说引擎的核心输出单元，包含：
- 章节草案（正文、梗概、场景列表）
- 叙事状态变更（角色状态变化、关系变化、伏笔变化）
- 生成过程的中间状态和检查结果

参考改造方案 §7.1 章节草案输出格式, §4.3.1 总编Agent输出
"""

import os
import json
import uuid
import shutil
import re
import difflib
from functools import lru_cache
from datetime import datetime
from typing import Dict, Any, List, Optional
from enum import Enum
from dataclasses import dataclass, field, asdict

from ..config import Config
from .. import writing_store as library
from ..writing_store import atomic_write_json, atomic_write_text


class ChapterStatus(str, Enum):
    CREATED = "created"
    PLANNING = "planning"
    GENERATING = "generating"
    REVIEWING = "reviewing"
    COMPLETED = "completed"
    FAILED = "failed"


class ChapterManager:
    """章节管理器 - 处理章节生成结果的持久化存储和检索"""

    CHAPTERS_DIR = os.path.join(Config.UPLOAD_FOLDER, 'novel_chapters')

    @classmethod
    def _ensure_chapters_dir(cls):
        os.makedirs(cls.CHAPTERS_DIR, exist_ok=True)

    @classmethod
    def _get_chapter_dir(cls, chapter_id: str) -> str:
        return os.path.join(cls.CHAPTERS_DIR, chapter_id)

    @classmethod
    def _get_versions_dir(cls, chapter_id: str) -> str:
        return os.path.join(cls._get_chapter_dir(chapter_id), 'versions')

    @classmethod
    def _safe_version_id(cls, version_id: str) -> str:
        raw = str(version_id or '').strip()
        if raw.endswith('.json'):
            raw = raw[:-5]
        allowed = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-')
        if not raw or '/' in raw or '\\' in raw or any(char not in allowed for char in raw):
            return ''
        return raw

    @classmethod
    def create_chapter(cls, project_id: str, chapter_number: int,
                       chapter_request: Optional[Dict] = None) -> Dict[str, Any]:
        """创建新章节记录"""
        cls._ensure_chapters_dir()

        chapter_id = f"ch_{uuid.uuid4().hex[:12]}"
        now = datetime.now().isoformat()

        chapter = {
            "chapter_id": chapter_id,
            "project_id": project_id,
            "chapter_number": chapter_number,
            "status": ChapterStatus.CREATED.value,
            "created_at": now,
            "updated_at": now,

            # 章节请求参数 (§6.2)
            "chapter_request": chapter_request or {},

            # 章节规划结果
            "planning": None,
            # { chapter_title, chapter_goal, scenes: [...], conflict_plan: {...}, expected_word_count }

            # 各Agent输出
            "chief_editor_output": None,
            "character_outputs": [],
            "conflict_output": None,
            "worldview_check": None,
            "foreshadowing_check": None,
            "timeline_check": None,
            "knowledge_permission_check": None,
            "style_polish": None,
            "character_arc_check": None,
            "reader_experience_check": None,
            "author_preference_learning": None,

            # 最终章节内容 (§7.1)
            "title": "",
            "summary": "",
            "scenes": [],
            # scenes: [{ title, location, characters, goal, conflict, result }]

            "draft_text": "",
            # 正文草案

            "word_count": 0,
            # 正文长度估算（中文按字符近似）

            "new_information": [],
            # 本章新增信息

            "character_state_changes": [],
            # 角色状态变化表
            # [{ character, before, after, reason }]

            "foreshadowing_changes": [],
            # 伏笔变化表
            # [{ id, content, status, note }]

            "next_chapter_hook": "",
            # 下一章钩子

            # 叙事状态增量更新
            "narrative_state_update": None,
            # 建议写回的叙事状态更新（需用户确认）

            # Agent执行日志
            "agent_log_path": None,
            "console_log_path": None,

            # 生成进度
            "progress": 0,
            "progress_message": "",

            # 推演分支（如果使用了推演功能）
            "branches": None,

            "error": None,
        }

        chapter_dir = cls._get_chapter_dir(chapter_id)
        os.makedirs(chapter_dir, exist_ok=True)
        os.makedirs(os.path.join(chapter_dir, 'logs'), exist_ok=True)
        os.makedirs(os.path.join(chapter_dir, 'drafts'), exist_ok=True)
        os.makedirs(cls._get_versions_dir(chapter_id), exist_ok=True)

        cls.save_chapter(chapter)
        return chapter

    @classmethod
    def save_chapter(cls, chapter: Dict[str, Any]) -> None:
        """保存章节数据"""
        chapter['updated_at'] = datetime.now().isoformat()
        chapter_dir = cls._get_chapter_dir(chapter['chapter_id'])
        meta_path = os.path.join(chapter_dir, 'chapter.json')

        atomic_write_json(meta_path, chapter)

    @classmethod
    def save_chapter_version(cls, chapter_id: str, reason: str = 'manual save') -> Optional[Dict[str, Any]]:
        """保存章节正文/标题/摘要版本快照，便于正文级回滚。"""
        chapter = cls.get_chapter(chapter_id)
        if not chapter:
            return None

        versions_dir = cls._get_versions_dir(chapter_id)
        os.makedirs(versions_dir, exist_ok=True)

        now = datetime.now().isoformat()
        version_id = f"version_{now.replace(':', '').replace('-', '').replace('.', '')}_{uuid.uuid4().hex[:6]}"
        payload = {
            "version_id": version_id,
            "chapter_id": chapter_id,
            "project_id": chapter.get('project_id'),
            "chapter_number": chapter.get('chapter_number'),
            "title": chapter.get('title', ''),
            "summary": chapter.get('summary', ''),
            "draft_text": chapter.get('draft_text', ''),
            "word_count": chapter.get('word_count', 0),
            "created_at": now,
            "reason": reason,
        }

        path = os.path.join(versions_dir, f'{version_id}.json')
        atomic_write_json(path, payload)
        return payload

    @classmethod
    def list_chapter_versions(cls, chapter_id: str) -> List[Dict[str, Any]]:
        """列出章节正文版本快照。"""
        versions_dir = cls._get_versions_dir(chapter_id)
        versions = []
        for version in library.paths(versions_dir):
            filename = version.name
            if not filename.endswith('.json'):
                continue
            try:
                with library.reader(version) as f:
                    data = json.load(f)
                versions.append({
                    "version_id": data.get('version_id') or filename[:-5],
                    "chapter_id": data.get('chapter_id') or chapter_id,
                    "chapter_number": data.get('chapter_number'),
                    "title": data.get('title', ''),
                    "summary": data.get('summary', ''),
                    "word_count": data.get('word_count', 0),
                    "created_at": data.get('created_at', ''),
                    "reason": data.get('reason', ''),
                    "draft_preview": str(data.get('draft_text') or '')[:180],
                })
            except Exception:
                continue

        versions.sort(key=lambda item: (item.get('created_at', ''), item.get('version_id', '')), reverse=True)
        return versions

    @classmethod
    def get_chapter_version(cls, chapter_id: str, version_id: str) -> Optional[Dict[str, Any]]:
        safe_id = cls._safe_version_id(version_id)
        if not safe_id:
            return None
        path = os.path.join(cls._get_versions_dir(chapter_id), f'{safe_id}.json')
        if not library.exists(path):
            return None
        with library.reader(path) as f:
            data = json.load(f)
        if data.get('chapter_id') and data.get('chapter_id') != chapter_id:
            return None
        return data

    @classmethod
    def diff_chapter_version(cls, chapter_id: str, version_id: str) -> Optional[str]:
        """对比当前正文与历史版本正文。"""
        chapter = cls.get_chapter(chapter_id)
        version = cls.get_chapter_version(chapter_id, version_id)
        if not chapter or not version:
            return None
        current = (chapter.get('draft_text') or '').splitlines(keepends=True)
        previous = (version.get('draft_text') or '').splitlines(keepends=True)
        return ''.join(difflib.unified_diff(
            previous,
            current,
            fromfile=f"{version.get('version_id', version_id)}",
            tofile='current',
        ))

    @classmethod
    def restore_chapter_version(cls, chapter_id: str, version_id: str) -> Optional[Dict[str, Any]]:
        """将章节正文/标题/摘要回滚到指定版本，并先保存当前快照。"""
        chapter = cls.get_chapter(chapter_id)
        version = cls.get_chapter_version(chapter_id, version_id)
        if not chapter or not version:
            return None

        cls.save_chapter_version(chapter_id, reason=f"before restore to {version_id}")
        chapter['title'] = version.get('title', chapter.get('title', ''))
        chapter['summary'] = version.get('summary', chapter.get('summary', ''))
        chapter['draft_text'] = version.get('draft_text', chapter.get('draft_text', ''))
        chapter['word_count'] = version.get('word_count', chapter.get('word_count', 0))
        chapter['restored_from_version'] = version.get('version_id') or version_id
        chapter['restored_at'] = datetime.now().isoformat()
        cls.save_chapter(chapter)
        cls.save_full_chapter_markdown(chapter_id, chapter.get('draft_text', ''))
        return chapter

    @classmethod
    def get_chapter(cls, chapter_id: str) -> Optional[Dict[str, Any]]:
        """获取章节"""
        chapter_dir = cls._get_chapter_dir(chapter_id)
        meta_path = os.path.join(chapter_dir, 'chapter.json')

        if not library.exists(meta_path):
            return None

        with library.reader(meta_path) as f:
            return json.load(f)

    @staticmethod
    @lru_cache(maxsize=4096)
    def _library_entry(path, mtime_ns, size, inode):
        # Atomic replacement changes the file identity. Cache only metadata,
        # never the manuscript or agent output, between library searches.
        with open(path, encoding='utf-8') as stream:
            item = json.load(stream)
        if not isinstance(item, dict):
            return None, ''
        return item.get('project_id'), str(item.get('updated_at') or '')

    @classmethod
    def library_stats(cls, chapter_ids=None):
        cls._ensure_chapters_dir()
        stats = {}
        for chapter_id in os.listdir(cls.CHAPTERS_DIR):
            path = os.path.join(cls._get_chapter_dir(chapter_id), 'chapter.json')
            try:
                stat = os.stat(path)
                pid, timestamp = cls._library_entry(path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
            except (OSError, ValueError):
                continue
            if not isinstance(pid, str):
                continue
            if chapter_ids is not None:
                chapter_ids.setdefault(pid, set()).add(chapter_id)
            count, last = stats.get(pid, (0, ''))
            stats[pid] = count + 1, max(last, timestamp)
        return stats

    @classmethod
    def list_chapters(cls, project_id: str) -> List[Dict[str, Any]]:
        """列出项目的所有章节"""
        if library.current:
            return library.current.chapters(project_id)
        cls._ensure_chapters_dir()

        chapters = []
        for chapter_id in os.listdir(cls.CHAPTERS_DIR):
            chapter = cls.get_chapter(chapter_id)
            if chapter and chapter.get('project_id') == project_id:
                chapters.append(chapter)

        chapters.sort(key=lambda c: c.get('chapter_number', 0))
        return chapters

    @classmethod
    def delete_chapter(cls, chapter_id: str) -> bool:
        """删除章节"""
        chapter_dir = cls._get_chapter_dir(chapter_id)

        if library.current:
            if not cls.get_chapter(chapter_id):
                return False
            library.current.delete('chapter_id', chapter_id)
            return True
        if not os.path.exists(chapter_dir):
            return False

        shutil.rmtree(chapter_dir)
        return True

    @classmethod
    def save_section_draft(cls, chapter_id: str, section_name: str, content: str) -> None:
        """保存章节中间草稿"""
        drafts_dir = os.path.join(cls._get_chapter_dir(chapter_id), 'drafts')
        os.makedirs(drafts_dir, exist_ok=True)

        draft_path = os.path.join(drafts_dir, f"{section_name}.md")
        atomic_write_text(draft_path, content)

    @classmethod
    def get_section_draft(cls, chapter_id: str, section_name: str) -> Optional[str]:
        """获取章节中间草稿"""
        draft_path = os.path.join(cls._get_chapter_dir(chapter_id), 'drafts', f"{section_name}.md")

        if not library.exists(draft_path):
            return None

        with library.reader(draft_path) as f:
            return f.read()

    @classmethod
    def save_agent_log(cls, chapter_id: str, log_entry: Dict[str, Any]) -> None:
        """追加Agent日志条目"""
        logs_dir = os.path.join(cls._get_chapter_dir(chapter_id), 'logs')
        os.makedirs(logs_dir, exist_ok=True)

        log_path = os.path.join(logs_dir, 'agent_log.jsonl')
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + '\n')

    @classmethod
    def get_agent_logs(cls, chapter_id: str, from_line: int = 0) -> List[Dict[str, Any]]:
        """获取Agent日志"""
        log_path = os.path.join(cls._get_chapter_dir(chapter_id), 'logs', 'agent_log.jsonl')

        if not os.path.exists(log_path):
            return []

        with open(log_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()

        logs = []
        for line in lines[from_line:]:
            try:
                logs.append(json.loads(line.strip()))
            except json.JSONDecodeError:
                continue

        return logs

    @staticmethod
    def _markdown_escape_table(value: Any) -> str:
        """转义 Markdown 表格单元格内容。"""
        text = "" if value is None else str(value)
        text = text.replace("|", "\\|")
        text = re.sub(r"\s+", " ", text).strip()
        return text

    @staticmethod
    def _as_list(value: Any) -> List[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        if isinstance(value, tuple):
            return list(value)
        return [value]

    @classmethod
    def _format_bullets(cls, values: Any, empty: str = "无") -> str:
        items = cls._as_list(values)
        rows = []
        for item in items:
            if item is None or item == "":
                continue
            if isinstance(item, (dict, list)):
                rows.append(f"- `{json.dumps(item, ensure_ascii=False)}`")
            else:
                rows.append(f"- {item}")
        return "\n".join(rows) if rows else f"- {empty}"

    @classmethod
    def _format_scenes(cls, scenes: Any) -> str:
        scene_items = cls._as_list(scenes)
        if not scene_items:
            return "- 无"

        blocks = []
        for index, scene in enumerate(scene_items, 1):
            if not isinstance(scene, dict):
                blocks.append(f"### 场景 {index}\n\n- 内容：{scene}")
                continue
            title = scene.get("title") or scene.get("scene_title") or f"场景 {index}"
            location = scene.get("location") or "-"
            time_value = scene.get("time") or scene.get("time_hint") or "-"
            characters = scene.get("characters") or scene.get("appearing_characters") or []
            if isinstance(characters, list):
                characters_text = "、".join(str(c) for c in characters) or "-"
            else:
                characters_text = str(characters)
            blocks.append(
                "\n".join([
                    f"### 场景 {index}：{title}",
                    "",
                    f"- 地点：{location}",
                    f"- 时间：{time_value}",
                    f"- 出场人物：{characters_text}",
                    f"- 场景目标：{scene.get('goal') or '-'}",
                    f"- 冲突：{scene.get('conflict') or '-'}",
                    f"- 结果：{scene.get('result') or '-'}",
                ])
            )
        return "\n\n".join(blocks)

    @classmethod
    def _format_state_changes(cls, changes: Any) -> str:
        rows = ["| 角色 | 变化前 | 变化后 | 原因 |", "|---|---|---|---|"]
        items = [c for c in cls._as_list(changes) if isinstance(c, dict)]
        if not items:
            rows.append("| - | - | - | - |")
            return "\n".join(rows)
        for item in items:
            rows.append(
                "| {character} | {before} | {after} | {reason} |".format(
                    character=cls._markdown_escape_table(item.get("character") or item.get("name") or "-"),
                    before=cls._markdown_escape_table(item.get("before") or "-"),
                    after=cls._markdown_escape_table(item.get("after") or "-"),
                    reason=cls._markdown_escape_table(item.get("reason") or "-"),
                )
            )
        return "\n".join(rows)

    @classmethod
    def _format_foreshadowing_changes(cls, changes: Any) -> str:
        rows = ["| 伏笔 | 状态 | 说明 |", "|---|---|---|"]
        items = [c for c in cls._as_list(changes) if isinstance(c, dict)]
        if not items:
            rows.append("| - | - | - |")
            return "\n".join(rows)
        for item in items:
            clue = item.get("id") or item.get("content") or item.get("description") or "-"
            rows.append(
                "| {clue} | {status} | {note} |".format(
                    clue=cls._markdown_escape_table(clue),
                    status=cls._markdown_escape_table(item.get("status") or item.get("type") or "-"),
                    note=cls._markdown_escape_table(item.get("note") or item.get("content") or item.get("description") or "-"),
                )
            )
        return "\n".join(rows)

    @classmethod
    def _format_check(cls, title: str, check: Any) -> str:
        if not check:
            return f"## {title}\n\n- 无"
        if not isinstance(check, dict):
            return f"## {title}\n\n{check}"
        if check.get('status') == 'incomplete':
            return f"## {title}\n\n- 未完成，请手动复核。"

        lines = [f"## {title}", ""]
        for key in (
            "risk_level",
            "passed",
            "overall_assessment",
            "summary",
            "reader_impact",
            "changed_summary",
            "hook_score",
            "tension_score",
            "clarity_score",
            "payoff_score",
            "confidence",
        ):
            if key in check:
                lines.append(f"- {key}: {check.get(key)}")

        for list_key in (
            "issues",
            "logic_holes",
            "timeline_risks",
            "permission_violations",
            "suggestions",
            "style_notes",
            "arc_changes",
            "ooc_risks",
            "next_arc_suggestions",
            "boring_segments",
            "reader_questions",
            "evidence",
        ):
            values = check.get(list_key)
            if values:
                lines.append(f"\n### {list_key}")
                lines.append(cls._format_bullets(values))

        if len(lines) <= 2:
            lines.append(f"```json\n{json.dumps(check, ensure_ascii=False, indent=2)}\n```")
        return "\n".join(lines)

    @classmethod
    def format_chapter_markdown(cls, chapter: Dict[str, Any]) -> str:
        """生成符合改造方案 §7.1 的结构化章节 Markdown。"""
        title = chapter.get("title") or f"第 {chapter.get('chapter_number', '')} 章"
        chapter_number = chapter.get("chapter_number", "")
        chapter_request = chapter.get("chapter_request") or {}
        planning = chapter.get("planning") or {}
        chapter_goal = chapter_request.get("chapter_goal") or planning.get("chapter_goal") or planning.get("chapter_goals")
        draft_text = chapter.get("draft_text") or ""

        parts = [
            f"# 第 {chapter_number} 章：{title}".strip(),
            "",
            "## 本章目标",
            "",
            cls._format_bullets(chapter_goal),
            "",
            "## 本章摘要",
            "",
            chapter.get("summary") or "无",
            "",
            "## 场景顺序",
            "",
            cls._format_scenes(chapter.get("scenes") or planning.get("scenes")),
            "",
            "## 正文草案",
            "",
            draft_text or "无",
            "",
            "## 本章新增信息",
            "",
            cls._format_bullets(chapter.get("new_information")),
            "",
            "## 人物状态变化",
            "",
            cls._format_state_changes(chapter.get("character_state_changes")),
            "",
            "## 伏笔变化",
            "",
            cls._format_foreshadowing_changes(chapter.get("foreshadowing_changes")),
            "",
            "## 下一章钩子",
            "",
            chapter.get("next_chapter_hook") or "无",
            "",
            cls._format_check("世界观检查", chapter.get("worldview_check")),
            "",
            cls._format_check("时间线检查", chapter.get("timeline_check")),
            "",
            cls._format_check("知识权限检查", chapter.get("knowledge_permission_check")),
            "",
            cls._format_check("伏笔检查", chapter.get("foreshadowing_check")),
            "",
            cls._format_check("文风润色 Agent", chapter.get("style_polish")),
            "",
            cls._format_check("人物弧光 Agent", chapter.get("character_arc_check")),
            "",
            cls._format_check("读者体验 Agent", chapter.get("reader_experience_check")),
            "",
            cls._format_check("作者偏好学习", chapter.get("author_preference_learning")),
            "",
            "## 生成元信息",
            "",
            f"- chapter_id: `{chapter.get('chapter_id', '')}`",
            f"- project_id: `{chapter.get('project_id', '')}`",
            f"- status: `{chapter.get('status', '')}`",
            f"- updated_at: `{chapter.get('updated_at', '')}`",
        ]

        return "\n".join(parts).rstrip() + "\n"

    @classmethod
    def save_structured_chapter_markdown(cls, chapter_id: str, chapter: Optional[Dict[str, Any]] = None) -> None:
        """保存结构化章节 Markdown，包含摘要、场景、正文、状态变化和检查结果。"""
        chapter = chapter or cls.get_chapter(chapter_id)
        if not chapter:
            return
        cls.save_full_chapter_markdown(chapter_id, cls.format_chapter_markdown(chapter))

    @classmethod
    def save_full_chapter_markdown(cls, chapter_id: str, markdown: str) -> None:
        """保存完整的章节Markdown文件"""
        chapter_dir = cls._get_chapter_dir(chapter_id)
        md_path = os.path.join(chapter_dir, 'full_chapter.md')
        atomic_write_text(md_path, markdown)

    @classmethod
    def get_full_chapter_markdown(cls, chapter_id: str) -> Optional[str]:
        """获取完整的章节Markdown文件"""
        md_path = os.path.join(cls._get_chapter_dir(chapter_id), 'full_chapter.md')

        if not library.exists(md_path):
            return None

        with library.reader(md_path) as f:
            return f.read()