"""
小说项目数据模型
扩展现有 Project 模型以支持小说创作引擎

数据结构参考改造方案 §6.1 项目级输入, §6.2 章节级输入, §6.3 推演级输入,
§9.1 项目目录结构, §9.2 记忆分层
"""

import os
import json
import uuid
import shutil
import copy
import difflib
from datetime import datetime
from typing import Dict, Any, List, Optional
from enum import Enum
from dataclasses import dataclass, field, asdict

from ..config import Config
from .. import writing_store as library_store
from ..writing_store import atomic_write_json, atomic_write_text


class NovelProjectStatus(str, Enum):
    """小说项目状态"""
    CREATED = "created"                          # 刚创建，尚未上传材料
    ONTOLOGY_GENERATED = "ontology_generated"    # 本体已生成
    GRAPH_BUILDING = "graph_building"             # 图谱构建中
    GRAPH_COMPLETED = "graph_completed"           # 图谱构建完成
    CHARACTERS_GENERATED = "characters_generated" # 角色卡已生成
    CONFIG_GENERATED = "config_generated"         # 叙事配置已生成
    READY = "ready"                               # 准备就绪，可以开始生成章节
    CHAPTER_GENERATING = "chapter_generating"     # 章节生成中
    FAILED = "failed"                             # 失败


@dataclass
class WorldSettings:
    """世界观设定"""
    background: str = ""                        # 世界背景描述
    rules: List[str] = field(default_factory=list)  # 核心规则
    factions: List[Dict[str, Any]] = field(default_factory=list)  # 势力列表
    timeline: List[str] = field(default_factory=list)  # 重要历史事件
    locations: List[Dict[str, Any]] = field(default_factory=list)  # 地点列表


@dataclass
class CharacterCard:
    """角色卡"""
    name: str = ""
    identity: str = ""                          # 身份
    role: str = ""                              # 主角/反派/配角
    public_goal: str = ""                       # 表层目标
    hidden_goal: str = ""                       # 隐藏目标
    fear: str = ""                              # 最大恐惧
    secret: str = ""                            # 秘密
    belief: str = ""                            # 核心信念
    flaw: str = ""                              # 缺陷
    arc: str = ""                               # 人物弧光
    speech_style: str = ""                       # 说话风格
    relationship: Dict[str, str] = field(default_factory=dict)  # 与其他角色的关系
    known_facts: List[str] = field(default_factory=list)  # 该角色已知信息
    forbidden_knowledge: List[str] = field(default_factory=list)  # 该角色不能知道的信息
    current_emotion: str = ""                   # 当前情绪
    arc_stage: str = ""                         # 人物弧光阶段
    # 关联图谱实体
    source_entity_uuid: Optional[str] = None
    source_entity_type: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'CharacterCard':
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class OutlineInfo:
    """大纲信息"""
    volume_structure: str = ""                  # 卷结构描述
    major_turning_points: List[str] = field(default_factory=list)  # 关键转折
    ending_direction: str = ""                  # 结局方向
    chapters: List[Dict[str, Any]] = field(default_factory=list)  # 章节规划列表


@dataclass
class StyleConfig:
    """风格配置"""
    narrative_person: str = "第三人称"            # 第一人称/第三人称/多视角
    sentence_style: str = "混合"                 # 短句/长句/混合
    tone: str = "冷峻"                           # 冷峻/轻松/压抑/幽默/文艺/商业化
    pacing: str = "中"                           # 快/中/慢
    dialogue_density: str = "中"                  # 低/中/高
    description_density: str = "中"               # 低/中/高
    forbidden_style: List[str] = field(default_factory=list)  # 禁用表达
    reference_excerpt: str = ""                   # 作者样章或目标风格片段
    reference_style_profile: str = ""             # 参考作品抽象后的风格画像（不放原文）
    prose_style_bible: str = ""                   # 项目级文风圣经
    fluency_rules: List[str] = field(default_factory=list)  # 通顺度硬规则
    rhythm_rules: List[str] = field(default_factory=list)   # 句式/节奏规则
    dialogue_style: str = ""                      # 对白风格
    imitation_policy: str = ""                    # 参考/仿写边界


@dataclass
class Foreshadowing:
    """伏笔"""
    id: str = ""
    content: str = ""                            # 伏笔内容
    first_appeared_in: str = ""                  # 首次出现在哪一章/场景
    visible_to_reader: bool = True                # 读者是否可见
    known_by_characters: List[str] = field(default_factory=list)  # 哪些角色知道
    intended_payoff: str = ""                    # 预期回收方式
    payoff_deadline: str = ""                    # 建议回收章节
    status: str = "planted"                      # planted/reinforced/paid_off/abandoned
    risk: str = "low"                            # low/medium/high


@dataclass
class CharacterState:
    """角色当前状态（每章更新）"""
    name: str = ""
    current_goal: str = ""                       # 当前目标
    current_emotion: str = ""                    # 当前情绪
    known_secrets: List[str] = field(default_factory=list)  # 已知秘密
    hidden_motivation: str = ""                  # 隐藏动机
    relationship_changes: Dict[str, str] = field(default_factory=dict)  # 关系变化
    next_tendency: str = ""                      # 下一步倾向


@dataclass
class NarrativeState:
    """叙事状态（每章更新后写回）"""
    character_states: List[Dict[str, Any]] = field(default_factory=list)  # 角色状态列表
    relationships: Dict[str, Dict[str, str]] = field(default_factory=dict)  # 关系矩阵
    foreshadowing: List[Dict[str, Any]] = field(default_factory=list)  # 伏笔列表
    timeline: List[Dict[str, Any]] = field(default_factory=list)  # 时间线
    reader_known_facts: List[str] = field(default_factory=list)  # 读者已知信息
    world_state: Dict[str, Any] = field(default_factory=dict)  # 世界状态变化

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'NarrativeState':
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ChapterRequest:
    """章节生成请求 (§6.2)"""
    chapter_number: int = 0
    chapter_title_hint: str = ""                  # 可选标题提示
    chapter_goal: List[str] = field(default_factory=list)  # 本章必须完成的目标
    required_events: List[str] = field(default_factory=list)  # 必须发生的事件
    appearing_characters: List[str] = field(default_factory=list)  # 出场角色
    location: str = ""                            # 场景地点
    emotional_target: str = ""                    # 本章希望读者感受到什么
    conflict_type: str = ""                       # 冲突类型
    secrets_to_reveal: List[str] = field(default_factory=list)  # 可以揭示的信息
    secrets_to_hide: List[str] = field(default_factory=list)  # 不能揭示的信息
    foreshadowing_to_add: List[str] = field(default_factory=list)  # 要新增的伏笔
    foreshadowing_to_payoff: List[str] = field(default_factory=list)  # 要回收的伏笔
    ending_hook: str = ""                         # 本章结尾钩子
    word_count: int = 3000                        # 目标字数


class NovelProjectManager:
    """
    小说项目管理器
    处理小说项目的持久化存储和检索
    """
    
    # 小说项目存储根目录
    NOVEL_PROJECTS_DIR = os.path.join(Config.UPLOAD_FOLDER, 'novel_projects')
    
    @classmethod
    def _ensure_projects_dir(cls):
        """确保小说项目目录存在"""
        os.makedirs(cls.NOVEL_PROJECTS_DIR, exist_ok=True)
    
    @classmethod
    def _get_project_dir(cls, project_id: str) -> str:
        """获取小说项目目录路径"""
        return os.path.join(cls.NOVEL_PROJECTS_DIR, project_id)
    
    @classmethod
    def _get_project_meta_path(cls, project_id: str) -> str:
        """获取小说项目元数据文件路径"""
        return os.path.join(cls._get_project_dir(project_id), 'novel_project.json')
    
    @classmethod
    def _get_chapters_dir(cls, project_id: str) -> str:
        """获取章节目录路径"""
        return os.path.join(cls._get_project_dir(project_id), 'chapters')
    
    @classmethod
    def _get_state_dir(cls, project_id: str) -> str:
        """获取叙事状态目录路径"""
        return os.path.join(cls._get_project_dir(project_id), 'memory')
    
    @classmethod
    def create_project(cls, name: str = "Unnamed Novel", genre: str = "",
                       core_hook: str = "", theme: str = "") -> Dict[str, Any]:
        """
        创建新的小说项目
        
        返回完整的小说项目数据字典
        """
        cls._ensure_projects_dir()
        
        project_id = f"novel_{uuid.uuid4().hex[:12]}"
        now = datetime.now().isoformat()
        
        project = {
            "project_id": project_id,
            "project_type": "novel",
            "name": name,
            "genre": genre,
            "core_hook": core_hook,
            "theme": theme,
            "tone": "",
            "pov": "第三人称",
            "target_length": "",
            "audience": "",
            "status": NovelProjectStatus.CREATED.value,
            "created_at": now,
            "updated_at": now,
            
            # 项目级输入 (§6.1)
            "world": asdict(WorldSettings()),
            "characters": [],  # List[CharacterCard dicts]
            "outline": asdict(OutlineInfo()),
            "style": asdict(StyleConfig()),
            
            # 关联的现有项目（用于复用图谱）
            "base_project_id": None,  # 关联的原始Project ID
            "graph_id": None,
            "graph_build_task_id": None,
            "character_generation_task_id": None,
            "narrative_config_task_id": None,
            
            # 文件信息
            "files": [],
            "total_text_length": 0,
            
            # 本体信息
            "ontology": None,
            "analysis_summary": "",
            
            # 叙事状态 (§9.2 记忆分层)
            "narrative_state": asdict(NarrativeState()),

            # 作者偏好长期记忆（由章节生成后增量学习，前端可编辑）
            "author_preferences": {
                "style_likes": [],
                "style_dislikes": [],
                "plot_preferences": [],
                "character_preferences": [],
                "revision_notes": [],
                "updated_at": None,
            },
            
            # 章节列表
            "chapters": [],  # List[chapter_id]
            
            # 错误信息
            "error": None,
        }
        
        # 创建目录结构 (§9.1 项目目录结构)
        project_dir = cls._get_project_dir(project_id)
        os.makedirs(os.path.join(project_dir, 'files'), exist_ok=True)
        os.makedirs(os.path.join(project_dir, 'world'), exist_ok=True)
        os.makedirs(os.path.join(project_dir, 'characters'), exist_ok=True)
        os.makedirs(os.path.join(project_dir, 'outline'), exist_ok=True)
        os.makedirs(os.path.join(project_dir, 'style'), exist_ok=True)
        os.makedirs(cls._get_chapters_dir(project_id), exist_ok=True)
        os.makedirs(cls._get_state_dir(project_id), exist_ok=True)
        os.makedirs(os.path.join(cls._get_state_dir(project_id), 'timeline'), exist_ok=True)
        os.makedirs(os.path.join(cls._get_state_dir(project_id), 'relationships'), exist_ok=True)
        os.makedirs(os.path.join(cls._get_state_dir(project_id), 'character_states'), exist_ok=True)
        os.makedirs(os.path.join(cls._get_state_dir(project_id), 'longform'), exist_ok=True)
        
        # 保存项目元数据
        cls.save_project(project)
        
        return project
    
    @classmethod
    def save_project(cls, project: Dict[str, Any]) -> None:
        """保存小说项目"""
        project['updated_at'] = datetime.now().isoformat()
        meta_path = cls._get_project_meta_path(project['project_id'])
        
        atomic_write_json(meta_path, project)
    
    @classmethod
    def get_project(cls, project_id: str) -> Optional[Dict[str, Any]]:
        """获取小说项目"""
        meta_path = cls._get_project_meta_path(project_id)
        
        if not library_store.exists(meta_path):
            return None
        
        with library_store.reader(meta_path) as f:
            return json.load(f)
    
    @classmethod
    def list_projects(cls, limit: int = 50) -> List[Dict[str, Any]]:
        return cls.search_projects(limit=limit)['data']

    @classmethod
    def search_projects(cls, query='', offset=0, limit=50, *, library=False):
        """Filter the whole library before paging, using the latest edit time."""
        if library_store.current:
            return library_store.current.books(query, offset, limit, library)
        cls._ensure_projects_dir()
        from .chapter import ChapterManager
        term = query.casefold().strip()
        chapter_ids = {} if library and term else None
        chapter_stats = ChapterManager.library_stats(chapter_ids) if library else {}
        matches, unreadable = [], 0
        matches_by_text = None
        if library and term:
            from ..repositories.library_index import matching_books
            matches_by_text = matching_books(term, chapter_ids, cls.NOVEL_PROJECTS_DIR,
                                             ChapterManager.CHAPTERS_DIR)
        for pid in os.listdir(cls.NOVEL_PROJECTS_DIR):
            try:
                book = cls.get_project(pid)
            except (OSError, ValueError):
                unreadable += 1
                continue
            if book is None:
                continue
            if not isinstance(book, dict) or book.get('project_id') != pid:
                unreadable += 1
                continue
            if book.get('project_type') != 'novel':
                continue
            if matches_by_text is not None:
                if pid not in matches_by_text:
                    continue
            elif term and not any(term in str(book.get(k) or '').casefold()
                                for k in ('name', 'genre', 'core_hook', 'hook', 'theme')):
                continue
            if library:
                count, latest = chapter_stats.get(pid, (0, ''))
                book['chapters_count'] = count
                book['updated_at'] = max(latest, str(book.get('updated_at') or book.get('created_at') or ''))
            matches.append(book)
        matches.sort(key=lambda p: (str(p.get('updated_at') or p.get('created_at') or ''),
                                    p['project_id']), reverse=True)
        data = matches[offset:offset+limit]
        return dict(data=data, count=len(data), total=len(matches), unreadable=unreadable,
                    has_more=offset+len(data) < len(matches))

    @classmethod
    def delete_project(cls, project_id: str) -> bool:
        """删除小说项目及其所有文件"""
        project_dir = cls._get_project_dir(project_id)
        
        if library_store.current:
            if not cls.get_project(project_id):
                return False
            library_store.current.delete('project_id', project_id)
            return True
        if not os.path.exists(project_dir):
            return False
        
        shutil.rmtree(project_dir)
        return True
    
    @classmethod
    def update_world(cls, project_id: str, world: Dict[str, Any]) -> Dict[str, Any]:
        """更新世界观设定"""
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")
        
        project['world'] = world
        cls.save_project(project)
        return project
    
    @classmethod
    def update_characters(cls, project_id: str, characters: List[Dict[str, Any]]) -> Dict[str, Any]:
        """更新角色卡列表"""
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")
        
        project['characters'] = characters
        cls.save_project(project)
        return project
    
    @classmethod
    def update_outline(cls, project_id: str, outline: Dict[str, Any]) -> Dict[str, Any]:
        """更新大纲"""
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")
        
        project['outline'] = outline
        cls.save_project(project)
        return project
    
    @classmethod
    def update_style(cls, project_id: str, style: Dict[str, Any]) -> Dict[str, Any]:
        """更新风格配置"""
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")
        
        project['style'] = style
        cls.save_project(project)
        return project

    @classmethod
    def update_author_preferences(cls, project_id: str, preferences: Dict[str, Any]) -> Dict[str, Any]:
        """更新作者长期偏好。"""
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")

        payload = preferences if isinstance(preferences, dict) else {}
        payload['updated_at'] = datetime.now().isoformat()
        project['author_preferences'] = payload

        state_dir = cls._get_state_dir(project_id)
        os.makedirs(state_dir, exist_ok=True)
        atomic_write_json(os.path.join(state_dir, 'author_preferences.json'), payload)

        cls.save_project(project)
        return project

    @staticmethod
    def _merge_unique_strings(existing: List[Any], incoming: List[Any], limit: int = 40) -> List[str]:
        merged: List[str] = []
        seen = set()
        for value in list(existing or []) + list(incoming or []):
            if value is None:
                continue
            text = str(value).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            merged.append(text)
            if len(merged) >= limit:
                break
        return merged

    @classmethod
    def merge_author_preference_learning(
        cls,
        project_id: str,
        learning: Dict[str, Any],
        source_chapter_id: str = "",
    ) -> Dict[str, Any]:
        """将章节生成得到的偏好建议增量合并进项目级作者偏好。"""
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")

        current = project.get('author_preferences') or {}
        learned = {}
        if isinstance(learning, dict):
            learned = learning.get('learned_preferences') or {}
        if not isinstance(learned, dict):
            learned = {}

        merged = dict(current)
        for key in ('style_likes', 'style_dislikes', 'plot_preferences', 'character_preferences', 'revision_notes'):
            merged[key] = cls._merge_unique_strings(current.get(key, []), learned.get(key, []))

        history = list(current.get('learning_history') or [])
        if learning:
            history.append({
                "chapter_id": source_chapter_id,
                "summary": learning.get('summary', ''),
                "confidence": learning.get('confidence', 0),
                "evidence": learning.get('evidence', [])[:6] if isinstance(learning.get('evidence', []), list) else [],
                "created_at": datetime.now().isoformat(),
            })
        merged['learning_history'] = history[-50:]
        merged['updated_at'] = datetime.now().isoformat()

        return cls.update_author_preferences(project_id, merged)
    
    @classmethod
    def update_narrative_state(cls, project_id: str, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        更新叙事状态（章节生成后写回）
        
        §14.3: 状态写回要人工确认
        这里只保存建议值，前端需要用户确认后才调用此接口
        """
        project = cls.get_project(project_id)
        if not project:
            raise ValueError(f"小说项目 {project_id} 不存在")
        
        project['narrative_state'] = state
        
        # 同时保存到 memory 目录的独立文件
        state_dir = cls._get_state_dir(project_id)
        os.makedirs(state_dir, exist_ok=True)
        atomic_write_json(os.path.join(state_dir, 'narrative_state.json'), state)
        
        cls.save_project(project)
        return project

    @classmethod
    def append_timeline_database(
        cls,
        project_id: str,
        chapter: Dict[str, Any],
        timeline_events: List[Any],
    ) -> List[Dict[str, Any]]:
        """维护长篇级时间线数据库。"""
        if library_store.current:
            from ..repositories.timeline_repository import TimelineRepository
            return TimelineRepository().append_chapter_events(project_id, chapter, timeline_events)
        state_dir = cls._get_state_dir(project_id)
        longform_dir = os.path.join(state_dir, 'longform')
        os.makedirs(longform_dir, exist_ok=True)
        db_path = os.path.join(longform_dir, 'timeline_db.json')

        if os.path.exists(db_path):
            try:
                with open(db_path, 'r', encoding='utf-8') as f:
                    existing = json.load(f)
                if not isinstance(existing, list):
                    existing = []
            except Exception:
                existing = []
        else:
            existing = []

        chapter_id = chapter.get('chapter_id', '')
        chapter_number = chapter.get('chapter_number')
        filtered = [
            item for item in existing
            if not (isinstance(item, dict) and item.get('chapter_id') == chapter_id)
        ]

        created_at = datetime.now().isoformat()
        normalized_events: List[Dict[str, Any]] = []
        for index, event in enumerate(timeline_events or [], 1):
            if isinstance(event, str):
                event_payload = {"event": event}
            elif isinstance(event, dict):
                event_payload = dict(event)
            else:
                continue
            event_payload.setdefault('event', event_payload.get('description') or event_payload.get('summary') or '')
            normalized = {
                **event_payload,
                "event_id": event_payload.get('event_id') or f"{chapter_id}_{index:03d}",
                "chapter_id": chapter_id,
                "chapter_number": chapter_number,
                "chapter_title": chapter.get('title', ''),
                "event_index": int(event_payload.get('event_index') or index),
                "created_at": event_payload.get('created_at') or created_at,
            }
            normalized_events.append(normalized)
            filtered.append(normalized)

        filtered.sort(key=lambda item: (item.get('chapter_number') or 0, item.get('event_index') or 0, item.get('event_id') or ''))
        atomic_write_json(db_path, filtered)

        try:
            from ..services.longform_timeline_store import LongformTimelineStore
            LongformTimelineStore.replace_chapter_events(project_id, chapter_id, normalized_events)
        except Exception:
            pass

        return normalized_events

    @classmethod
    def get_timeline_database(cls, project_id: str) -> List[Dict[str, Any]]:
        """读取长篇级时间线数据库。"""
        if library_store.current:
            from ..repositories.timeline_repository import TimelineRepository
            return TimelineRepository().get_project_events(project_id)
        try:
            from ..services.longform_timeline_store import LongformTimelineStore
            postgres_events = LongformTimelineStore.fetch_project_events(project_id)
            if postgres_events:
                return postgres_events
        except Exception:
            pass

        db_path = os.path.join(cls._get_state_dir(project_id), 'longform', 'timeline_db.json')
        if not os.path.exists(db_path):
            return []
        with open(db_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, list) else []


    @staticmethod
    def _safe_checkpoint_ref(path: str, checkpoints_dir: str) -> str:
        """将 checkpoint 文件引用保存为相对路径，避免跨机器绝对路径漂移。"""
        try:
            return os.path.relpath(path, checkpoints_dir)
        except ValueError:
            return path

    @classmethod
    def save_narrative_state_checkpoint(
        cls,
        project_id: str,
        chapter_id: str,
        before_state: Dict[str, Any],
        update_state: Dict[str, Any],
        after_state: Dict[str, Any],
        merge_strategy: str = "merge",
    ) -> Dict[str, str]:
        """
        保存叙事状态写回检查点。

        每次人工确认写回前后都落盘，避免一次错误写回污染长篇记忆后无法追溯。
        产物：
        - state_before_<chapter>.json
        - state_update_<chapter>.json
        - state_after_<chapter>.json
        - state_diff_<chapter>.patch
        - manifest_<chapter>.json
        """
        state_dir = cls._get_state_dir(project_id)
        checkpoints_dir = os.path.join(state_dir, "checkpoints")
        os.makedirs(checkpoints_dir, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_chapter_id = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in chapter_id)
        prefix = f"{timestamp}_{safe_chapter_id}"

        before_path = os.path.join(checkpoints_dir, f"state_before_{prefix}.json")
        update_path = os.path.join(checkpoints_dir, f"state_update_{prefix}.json")
        after_path = os.path.join(checkpoints_dir, f"state_after_{prefix}.json")
        diff_path = os.path.join(checkpoints_dir, f"state_diff_{prefix}.patch")
        manifest_path = os.path.join(checkpoints_dir, f"manifest_{prefix}.json")

        before_text = json.dumps(before_state or {}, ensure_ascii=False, indent=2, sort_keys=True)
        update_text = json.dumps(update_state or {}, ensure_ascii=False, indent=2, sort_keys=True)
        after_text = json.dumps(after_state or {}, ensure_ascii=False, indent=2, sort_keys=True)

        atomic_write_text(before_path, before_text + "\n")
        atomic_write_text(update_path, update_text + "\n")
        atomic_write_text(after_path, after_text + "\n")

        diff = difflib.unified_diff(
            before_text.splitlines(keepends=True),
            after_text.splitlines(keepends=True),
            fromfile=f"before/{chapter_id}",
            tofile=f"after/{chapter_id}",
        )
        atomic_write_text(diff_path, "".join(diff))

        manifest = {
            "project_id": project_id,
            "chapter_id": chapter_id,
            "created_at": datetime.now().isoformat(),
            "merge_strategy": merge_strategy,
            "before": cls._safe_checkpoint_ref(before_path, checkpoints_dir),
            "update": cls._safe_checkpoint_ref(update_path, checkpoints_dir),
            "after": cls._safe_checkpoint_ref(after_path, checkpoints_dir),
            "diff": cls._safe_checkpoint_ref(diff_path, checkpoints_dir),
        }
        atomic_write_json(manifest_path, manifest)

        return {
            "before": cls._safe_checkpoint_ref(before_path, checkpoints_dir),
            "update": cls._safe_checkpoint_ref(update_path, checkpoints_dir),
            "after": cls._safe_checkpoint_ref(after_path, checkpoints_dir),
            "diff": cls._safe_checkpoint_ref(diff_path, checkpoints_dir),
            "manifest": cls._safe_checkpoint_ref(manifest_path, checkpoints_dir),
        }
    
    @classmethod
    def save_file_to_project(cls, project_id: str, file_storage, original_filename: str) -> Dict[str, str]:
        """保存上传的文件到小说项目目录"""
        files_dir = os.path.join(cls._get_project_dir(project_id), 'files')
        os.makedirs(files_dir, exist_ok=True)
        
        ext = os.path.splitext(original_filename)[1].lower()
        safe_filename = f"{uuid.uuid4().hex}{ext}"
        file_path = os.path.join(files_dir, safe_filename)
        
        with open(file_path, 'xb') as stream:
            if library_store.current:
                from pathlib import Path
                library_store.current.on_rollback(Path(file_path).unlink, missing_ok=True)
            file_storage.save(stream)
        file_size = os.path.getsize(file_path)
        
        return {
            "original_filename": original_filename,
            "saved_filename": safe_filename,
            "path": file_path,
            "size": file_size
        }
    
    @classmethod
    def save_extracted_text(cls, project_id: str, text: str) -> None:
        """保存提取的文本"""
        text_path = os.path.join(cls._get_project_dir(project_id), 'extracted_text.txt')
        atomic_write_text(text_path, text)
    
    @classmethod
    def get_extracted_text(cls, project_id: str) -> Optional[str]:
        """获取提取的文本"""
        text_path = os.path.join(cls._get_project_dir(project_id), 'extracted_text.txt')
        
        if not library_store.exists(text_path):
            return None
        
        with library_store.reader(text_path) as f:
            return f.read()