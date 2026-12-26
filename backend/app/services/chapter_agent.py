"""
总编/叙事主笔Agent - 小说引擎核心

总编Agent是整个小说创作系统的最高裁剪层，负责：
- 接收所有Agent的输出
- 判断哪些内容能进入正文
- 控制章节节奏
- 统一叙事视角
- 将模拟结果转成可读章节

参考改造方案 §5.2 总编/叙事主笔Agent, §8.1 单章生成流程, §10.1 总编Prompt核心
"""

import os
import json
import traceback
from bisect import insort
from typing import Dict, Any, List, Optional, Callable
from datetime import datetime

from ..config import Config
from ..chapter_usage import stage
from ..utils.llm_client import LLMClient
from ..utils.logger import get_logger
from ..utils.locale import get_language_instruction
from ..models.chapter import ChapterManager, ChapterStatus
from ..models.novel_project import NovelProjectManager, NarrativeState
from ..services.zep_tools import ZepToolsService
from . import continuity
from .passage_recall import PassageRecall, parse_chapter_number

logger = get_logger('fateloom.chapter_agent')

CHIEF_EDITOR_SYSTEM_PROMPT = """你是这部小说的总编和叙事主笔。
你的任务不是预测现实，而是根据当前故事状态生成最有叙事价值、人物行为合理、风格统一的章节草案。

你必须遵守：
1. 人物行为必须符合人物卡和已发生剧情。
2. 不得让角色知道其不该知道的信息。
3. 不得破坏世界观规则。
4. 每章必须有明确冲突、变化和钩子。
5. 优先选择既合理又有戏剧张力的路线。
6. 输出应是小说创作材料，而不是分析报告。

输出格式你必须严格遵循：
- 章节标题
- 本章摘要（200字以内）
- 场景顺序（每个场景包含：出场人物、地点、冲突、结果）
- 正文草案（完整故事文本）
- 本章新增信息（列表）
- 人物状态变化表
- 伏笔变化表
- 下一章钩子"""


def _review_object(response):
    if isinstance(response, str):
        response = json.loads(response)
    if not isinstance(response, dict):
        raise ValueError('Unexpected review format')
    return response


def _valid_state_update(update):
    """Check the structures used by the editor and by the state merge operation."""
    if update is None:
        return True
    if not isinstance(update, dict):
        return False
    for field, key in [('character_states', 'name'), ('foreshadowing', 'id')]:
        entries = update.get(field, [])
        if not isinstance(entries, list) or any(
            not isinstance(item, dict) or not isinstance(item.get(key), (str, int))
            for item in entries
        ):
            return False
    facts = update.get('reader_known_facts', [])
    return (isinstance(facts, list) and all(isinstance(fact, str) for fact in facts)
            and isinstance(update.get('relationships', {}), dict)
            and isinstance(update.get('world_state', {}), dict)
            and isinstance(update.get('timeline'), (list, str, dict, type(None))))


def _prompt_request(request):
    """Keep retrieval controls out of model inputs and preserve the saved request."""
    prompt = {key: value for key, value in request.items() if key != 'recall_chars'}
    config = prompt.get('narrative_config')
    if isinstance(config, dict) and isinstance(config.get('pacing'), dict) and prompt.get('word_count'):
        pacing = {**config['pacing'], 'target_word_count': prompt['word_count']}
        prompt['narrative_config'] = {**config, 'pacing': pacing}
    return prompt


class ChiefEditorAgent:
    """总编/叙事主笔Agent"""

    def __init__(self, graph_id: str, project_id: str,
                 chapter_request: Optional[Dict] = None):
        self.graph_id = graph_id
        self.project_id = project_id
        self.chapter_request = chapter_request or {}

        self.llm = LLMClient(
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            model=Config.LLM_MODEL_NAME,
        )

        self.project = NovelProjectManager.get_project(project_id) or {}
        self.world = self.project.get('world', {})
        self.characters = self.project.get('characters', [])
        self.outline = self.project.get('outline', {})
        self.style = self.project.get('style', {})
        self.narrative_state = self.project.get('narrative_state', {})
        self.narrative_config = self.project.get('narrative_config', {})
        self.chapter_plan = self.project.get('chapter_plan', {})
        self.author_preferences = self.project.get('author_preferences', {})
        self._context_number = None
        self.passage_context = ''
        self.memory = ''
        self.previous_chapters = []
        self.story_progression = None
        # Legacy callers can supply just a chapter ID to generate_chapter.
        # Wait for the target before reading any history in that case.
        if 'chapter_number' in self.chapter_request:
            self._prepare_context()

        self.zep_tools = ZepToolsService()

    def _prepare_context(self):
        self._context_number = parse_chapter_number(self.chapter_request.get('chapter_number'))
        self.previous_chapters = self._load_previous_chapters()
        self.story_progression = self._build_story_progression()
        self.memory = continuity.context_for_chapter(self.project_id, self._context_number)


    def _chapter_draft_max_tokens(self) -> int:
        """Return output-token cap for full chapter text generation/polishing."""
        configured = int(getattr(Config, "NOVEL_CHAPTER_DRAFT_MAX_TOKENS", 0) or 0)
        if configured > 0:
            return configured
        return int(getattr(Config, "LLM_MAX_TOKENS", 4096) or 4096)

    def _is_retryable_llm_timeout(self, exc: Exception) -> bool:
        """Best-effort detection for upstream/proxy timeouts worth chunking around."""
        text = str(exc).lower()
        return any(marker in text for marker in (
            "error code: 524",
            "origin_response_timeout",
            "timed out",
            "timeout",
            "connection error",
            "api connection",
        ))

    def _target_chapter_word_count(self, chapter_request: Dict[str, Any], default: int = 3000) -> int:
        try:
            value = int(chapter_request.get("word_count") or chapter_request.get("target_word_count") or default)
        except (TypeError, ValueError):
            value = default
        return max(500, min(12000, value))

    def _build_chapter_metadata_fallback(
        self,
        chapter_number: int,
        planning: Dict[str, Any],
        chapter_request: Dict[str, Any],
        draft_text: str,
        scene_results: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Build safe structured metadata when long-form drafting is chunked."""
        title = (
            planning.get("chapter_title")
            or chapter_request.get("chapter_title_hint")
            or chapter_request.get("source_plan_title")
            or f"第{chapter_number}章"
        )
        if not str(title).startswith(f"第{chapter_number}章") and not str(title).startswith(f"第 {chapter_number} 章"):
            title = f"第{chapter_number}章：{title}"

        scenes = planning.get("scenes") if isinstance(planning.get("scenes"), list) else []
        if not scenes and scene_results:
            scenes = [item.get("scene") for item in scene_results if isinstance(item.get("scene"), dict)]
        required_events = chapter_request.get("required_events") or []
        new_information = []
        for item in (chapter_request.get("secrets_to_reveal") or []):
            if item:
                new_information.append(str(item))
        for event in required_events:
            if event:
                new_information.append(f"本章完成事件：{event}")

        foreshadowing_changes = []
        for idx, item in enumerate(chapter_request.get("foreshadowing_to_add") or [], start=1):
            foreshadowing_changes.append({
                "id": f"ch{chapter_number}_clue_{idx}",
                "content": str(item),
                "status": "planted",
                "note": "来自章节规划的伏笔要求",
            })
        for idx, item in enumerate(chapter_request.get("foreshadowing_to_payoff") or [], start=1):
            foreshadowing_changes.append({
                "id": f"ch{chapter_number}_payoff_{idx}",
                "content": str(item),
                "status": "paid_off",
                "note": "来自章节规划的回收要求",
            })

        characters = chapter_request.get("appearing_characters") or []
        if not characters and scenes:
            seen = []
            for scene in scenes:
                for name in scene.get("characters", []) if isinstance(scene, dict) else []:
                    if name not in seen:
                        seen.append(name)
            characters = seen

        character_state_changes = [
            {
                "character": name,
                "before": "承接上一章状态",
                "after": "经历本章冲突后产生新的处境与倾向",
                "reason": "本章事件推动",
            }
            for name in characters[:8]
        ]
        timeline_event = {
            "date": f"第{chapter_number}章",
            "location": chapter_request.get("location") or "",
            "event": chapter_request.get("chapter_requirement") or "；".join(required_events),
            "characters": characters,
            "cause_and_effect": chapter_request.get("conflict_type") or "章节冲突推进",
        }
        return {
            "title": title,
            "summary": planning.get("chapter_goal") if isinstance(planning.get("chapter_goal"), str) else (chapter_request.get("chapter_requirement") or "本章按规划推进主线冲突。"),
            "scenes": scenes,
            "draft_text": draft_text,
            "new_information": new_information[:12],
            "character_state_changes": character_state_changes,
            "foreshadowing_changes": foreshadowing_changes,
            "next_chapter_hook": chapter_request.get("ending_hook") or "下一章继续推进更高层危机。",
            "narrative_state_update": {
                "character_states": [
                    {"name": name, "current_goal": "隐藏底牌并应对下一轮危机", "current_emotion": "警惕", "next_tendency": "继续藏拙试探"}
                    for name in characters[:8]
                ],
                "relationships": {},
                "foreshadowing": [
                    {"id": item["id"], "content": item["content"], "status": item["status"], "risk": "medium"}
                    for item in foreshadowing_changes
                ],
                "timeline": [timeline_event],
                "reader_known_facts": new_information[:12],
                "world_state": {},
            },
            "chunked_generation": bool(scene_results),
        }

    def _draft_scene_chunk(
        self,
        *,
        chapter_number: int,
        scene_index: int,
        scene_count: int,
        scene: Dict[str, Any],
        planning: Dict[str, Any],
        character_outputs: List[Dict],
        conflict_result: Dict,
        chapter_request: Dict,
        previous_scene_text: str,
        scene_word_count: int,
    ) -> Dict[str, Any]:
        """Generate one scene body to avoid upstream 120s proxy timeouts."""
        prompt = f"""{CHIEF_EDITOR_SYSTEM_PROMPT}

你正在生成第 {chapter_number} 章的第 {scene_index}/{scene_count} 个场景。只生成这个场景，不要重写整章。

## 本场景规划
{json.dumps(scene, ensure_ascii=False, indent=2)}

## 全章规划
{json.dumps(planning, ensure_ascii=False, indent=2)}

## 角色互动推演结果
{json.dumps(character_outputs, ensure_ascii=False, indent=2)}

## 冲突设计方案
{json.dumps(conflict_result, ensure_ascii=False, indent=2)}

## 本章要求
{json.dumps(_prompt_request(chapter_request), ensure_ascii=False, indent=2)}

## 已写出的前序场景末尾（只用于承接，不要重复）
{previous_scene_text[-1200:]}

## 前文已确认事实（按角色区分）
{self.memory}{self.passage_context}

## 连续创作硬约束
{self._continuation_rules(chapter_number)}

请输出JSON格式：
```json
{{
  "scene_title": "场景标题",
  "scene_text": "本场景正文，目标{scene_word_count}字；至少{max(420, int(scene_word_count * 0.85))}字，最多{int(scene_word_count * 1.08)}字；严禁超长，必须可直接拼接进章节正文",
  "scene_summary": "50字以内",
  "new_information": ["本场景新增信息"],
  "state_notes": ["人物/伏笔/时间线变化"]
}}
```
"""
        response = self.llm.chat_json(
            [
                {"role": "system", "content": get_language_instruction()},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
            max_tokens=max(900, min(self._chapter_draft_max_tokens(), scene_word_count + 500)),
        )
        return response if isinstance(response, dict) else {"scene_text": str(response or "")}

    def _draft_chapter_chunked(
        self,
        chapter_number: int,
        planning: Dict[str, Any],
        character_outputs: List[Dict],
        conflict_result: Dict,
        chapter_request: Dict,
    ) -> Dict[str, Any]:
        """Chunked long-chapter generation fallback for providers with short proxy read timeouts."""
        scenes = planning.get("scenes") if isinstance(planning.get("scenes"), list) else []
        if not scenes:
            scenes = [{
                "title": "本章主场景",
                "location": chapter_request.get("location", ""),
                "characters": chapter_request.get("appearing_characters", []),
                "goal": chapter_request.get("chapter_requirement", ""),
                "conflict": chapter_request.get("conflict_type", ""),
                "result": chapter_request.get("ending_hook", ""),
            }]
        target_words = self._target_chapter_word_count(chapter_request)
        # The prompt says "字". Models often overshoot scene-level targets, so
        # request a conservative per-scene size and cap output tokens tightly.
        scene_word_count = max(500, int(target_words / max(1, len(scenes)) * 0.75))
        scene_results: List[Dict[str, Any]] = []
        texts: List[str] = []
        for idx, scene in enumerate(scenes, start=1):
            try:
                result = self._draft_scene_chunk(
                    chapter_number=chapter_number,
                    scene_index=idx,
                    scene_count=len(scenes),
                    scene=scene,
                    planning=planning,
                    character_outputs=character_outputs,
                    conflict_result=conflict_result,
                    chapter_request=chapter_request,
                    previous_scene_text="\n\n".join(texts),
                    scene_word_count=scene_word_count,
                )
            except Exception as exc:
                logger.warning("分场景生成失败，使用场景梗概兜底: chapter=%s scene=%s error=%s", chapter_number, idx, exc)
                result = {
                    "scene_title": scene.get("title") or f"场景{idx}",
                    "scene_text": (
                        f"【{scene.get('title') or f'场景{idx}'}】\n"
                        f"{scene.get('goal') or chapter_request.get('chapter_requirement', '')}\n"
                        f"冲突：{scene.get('conflict') or chapter_request.get('conflict_type', '')}\n"
                        f"结果：{scene.get('result') or chapter_request.get('ending_hook', '')}"
                    ),
                    "scene_summary": scene.get("result", ""),
                    "new_information": [],
                    "state_notes": [],
                    "error": str(exc),
                }
            text = str(result.get("scene_text") or "").strip()
            if text:
                texts.append(text)
            scene_results.append({"scene": scene, "result": result})
        draft_text = "\n\n".join(texts).strip()
        metadata = self._build_chapter_metadata_fallback(chapter_number, planning, chapter_request, draft_text, scene_results)
        metadata["chunked_generation_reason"] = "full_chapter_request_timeout_or_failure"
        metadata["scene_generation_results"] = scene_results
        return metadata

    def _load_previous_chapters(self, limit: int = 8) -> List[Dict[str, Any]]:
        """同一次遍历收集近期摘要与相关正文，只有摘要进入共享上下文。"""
        current_number = self._context_number
        if current_number is None and 'chapter_number' in self.chapter_request:
            self.narrative_state = {}
            return []
        try:
            chapters = ChapterManager.list_chapters(self.project_id)
        except Exception:
            if current_number is not None:
                self.narrative_state = {}
            return []

        recall = PassageRecall(self.chapter_request)

        # Rewriting an earlier chapter must not pull the ending from the live book state.
        earlier_state = {}
        has_later_state = False
        previous = []
        for chapter in chapters:
            if not isinstance(chapter, dict) or chapter.get('project_id') != self.project_id:
                continue
            number = parse_chapter_number(chapter.get('chapter_number'))
            if number is None:
                continue
            body = chapter.get('draft_text', chapter.get('draft'))
            if current_number is not None and number >= current_number:
                has_later_state |= bool(number > current_number or body or chapter.get('summary')
                                        or chapter.get('narrative_state_confirmed'))
                continue
            if (chapter.get('generation_task_id')
                    or chapter.get('status') in ('planning', 'generating', 'reviewing', 'rolled_back')
                    or chapter.get('narrative_state_writeback_status') == 'rolled_back'):
                continue
            if chapter.get('narrative_state_confirmed') and chapter.get('confirmed_narrative_state'):
                earlier_state = chapter['confirmed_narrative_state']
            if current_number is not None and body and recall.terms:
                recall.add(number, body)
            if not body and not chapter.get('summary'):
                continue
            insort(previous, {
                "chapter_id": chapter.get("chapter_id", ""),
                "chapter_number": number,
                "title": chapter.get("title", ""),
                "summary": chapter.get("summary", ""),
                "next_chapter_hook": chapter.get("next_chapter_hook", ""),
                "new_information": chapter.get("new_information", [])[:8],
                "character_state_changes": chapter.get("character_state_changes", [])[:8],
                "foreshadowing_changes": chapter.get("foreshadowing_changes", [])[:8],
                "narrative_state_confirmed": bool(chapter.get("narrative_state_confirmed")),
            }, key=lambda item: item['chapter_number'])
            if len(previous) > limit:
                previous.pop(0)

        self.passage_context = recall.render()
        if has_later_state:
            self.narrative_state = earlier_state
        return previous

    def _build_story_progression(self) -> Dict[str, Any]:
        """构建连续章节推进上下文，防止下一章重写开篇。"""
        if not self.previous_chapters:
            return {
                "previous_chapter_count": 0,
                "last_chapter": None,
                "recent_summaries": [],
                "open_hooks": [],
            }

        last_chapter = self.previous_chapters[-1]
        open_hooks = [
            item.get("next_chapter_hook")
            for item in self.previous_chapters
            if item.get("next_chapter_hook")
        ]
        recent_summaries = [
            {
                "chapter_number": item.get("chapter_number"),
                "title": item.get("title"),
                "summary": item.get("summary"),
            }
            for item in self.previous_chapters
        ]
        return {
            "previous_chapter_count": len(self.previous_chapters),
            "last_chapter": {
                "chapter_number": last_chapter.get("chapter_number"),
                "title": last_chapter.get("title"),
                "summary": last_chapter.get("summary"),
                "next_chapter_hook": last_chapter.get("next_chapter_hook"),
            },
            "recent_summaries": recent_summaries,
            "open_hooks": open_hooks[-5:],
        }

    def _story_progression_text(self) -> str:
        text = (json.dumps(self.story_progression, ensure_ascii=False, indent=2)
                if self.previous_chapters else '这是第一章：需要建立开篇、核心冲突和读者钩子。')
        if self.memory:
            text += '\n作者已确认的前文事实。仅列出的角色知情，不得推定其他角色知情。\n' + self.memory
        return text

    def _continuation_rules(self, chapter_number: int) -> str:
        if not self.previous_chapters:
            return f"第 {chapter_number} 章是开篇章，可以建立故事起点，但仍要留下后续钩子。"

        last = self.story_progression.get("last_chapter") or {}
        last_no = last.get("chapter_number")
        return f"""第 {chapter_number} 章必须作为第 {last_no} 章之后的连续推进章节。
硬性规则：
1. 不得重写第一章、不得重新介绍已完成的开篇事件。
2. 必须承接上一章摘要与 next_chapter_hook。
3. 至少推进一个新事件、一次关系变化或一个伏笔状态变化。
4. 如果作者没有填写本章目标，你要基于上一章钩子和当前叙事状态自动推荐下一步剧情。
5. 标题、摘要、正文都必须体现这是第 {chapter_number} 章，而不是第一章改写。"""

    def generate_chapter(self, chapter_id: str,
                         progress_callback: Optional[Callable] = None) -> Dict[str, Any]:
        """
        生成章节草案（单章生成流程 §8.1）

        流程：
        1. 章节规划器拆解本章任务
        2. 从记忆库读取相关角色、世界观、伏笔、时间线
        3. 角色 Agent 进行多轮互动推演
        4. 冲突推动 Agent 注入压力和转折
        5. 世界观校验 Agent 检查合理性
        6. 总编 Agent 选择最优剧情路线
        7. 主笔生成章节草案
        8. 风格润色 Agent 统一语言
        9. 伏笔 / 时间线 / 人物弧光检查
        10. 输出章节草案与状态更新
        """
        try:
            chapter = ChapterManager.get_chapter(chapter_id)
            if not chapter:
                raise ValueError(f"章节 {chapter_id} 不存在")
            chapter_number = parse_chapter_number(chapter.get('chapter_number'))
            if (chapter.get('project_id') != self.project_id or chapter_number is None
                    or ('chapter_number' in self.chapter_request and chapter_number != self._context_number)):
                raise ValueError('生成目标与当前作品或章节不一致')
            if self._context_number is None:
                request = self.chapter_request or chapter.get('chapter_request') or {}
                self.chapter_request = {**request, 'chapter_number': chapter_number}
                self._prepare_context()

            if progress_callback:
                progress_callback("planning", 0, "总编正在规划章节...")

            chapter_request = self.chapter_request

            planning_result = self._plan_chapter(chapter_number, chapter_request)

            if progress_callback:
                progress_callback("planning", 100, "章节规划完成")

            if progress_callback:
                progress_callback("character_simulation", 0, "角色互动推演中...")

            character_outputs = self._simulate_characters(planning_result, chapter_request)

            if progress_callback:
                progress_callback("character_simulation", 100, "角色互动推演完成")

            if progress_callback:
                progress_callback("conflict_push", 0, "冲突推动中...")

            conflict_result = self._push_conflict(planning_result, character_outputs, chapter_request)

            if progress_callback:
                progress_callback("conflict_push", 100, "冲突推动完成")

            if progress_callback:
                progress_callback("drafting", 0, "总编正在起草章节...")

            draft_result = self._draft_chapter(
                chapter_number=chapter_number,
                planning=planning_result,
                character_outputs=character_outputs,
                conflict_result=conflict_result,
                chapter_request=chapter_request,
            )

            if progress_callback:
                progress_callback("drafting", 80, "章节草案生成完成，文风润色中...")

            if not isinstance(draft_result, dict) or not isinstance(draft_result.get('draft_text'), str) or not draft_result['draft_text'].strip():
                raise ValueError('未生成有效正文')
            # An unavailable secondary call must not discard a complete manuscript.
            incomplete = []
            valid_state = _valid_state_update(draft_result.get('narrative_state_update'))
            if not valid_state:
                draft_result['narrative_state_update'] = None
                incomplete.append('narrative_state_update')

            def unavailable(name):
                incomplete.append(name)
                return {'status': 'incomplete', 'passed': False, 'applied': False}

            def optional(name, run, *args, **kwargs):
                try:
                    data = run(*args, **kwargs)
                    if not isinstance(data, dict) or not data or data.get('status') == 'incomplete':
                        raise ValueError('Incomplete report')
                    return data
                except (ValueError, RuntimeError, TimeoutError, ConnectionError) as exc:
                    logger.warning('Incomplete post-draft step %s (%s)', name, type(exc).__name__)
                    return unavailable(name)

            style_polish = optional('style_polish', self._polish_style, draft_result, chapter_number=chapter_number)
            polished_text = style_polish.get("polished_draft_text") if isinstance(style_polish, dict) else ""
            if polished_text and style_polish.get("applied", True):
                draft_result["draft_text"] = polished_text
                draft_result["style_polished"] = True

            length_adjustment = optional('length_adjustment', self._adjust_chapter_length,
                draft_result=draft_result,
                chapter_request=chapter_request,
                chapter_number=chapter_number,
            )
            if length_adjustment.get("applied") and length_adjustment.get("adjusted_draft_text"):
                draft_result["draft_text"] = length_adjustment["adjusted_draft_text"]
                draft_result["length_adjusted"] = True
                draft_result["length_adjustment_summary"] = length_adjustment.get("changed_summary", "")

            if progress_callback:
                progress_callback("drafting", 95, "文风润色完成，正在进行审查...")

            if progress_callback:
                progress_callback("review", 0, "世界观校验中...")

            worldview_check = optional('worldview_check', self._check_worldview, draft_result)

            if progress_callback:
                progress_callback("review", 35, "世界观校验完成，时间线检查中...")

            timeline_check = (optional('timeline_check', self._check_timeline, draft_result)
                              if valid_state else unavailable('timeline_check'))

            if progress_callback:
                progress_callback("review", 55, "时间线检查完成，知识权限检查中...")

            knowledge_permission_check = optional('knowledge_permission_check', self._check_knowledge_permissions,
                draft_result=draft_result,
                character_outputs=character_outputs,
                chapter_request=chapter_request,
            )

            if progress_callback:
                progress_callback("review", 75, "知识权限检查完成，伏笔检查中...")

            foreshadowing_check = optional('foreshadowing_check', self._check_foreshadowing, draft_result)

            if progress_callback:
                progress_callback("review", 85, "伏笔检查完成，人物弧光检查中...")

            character_arc_check = optional('character_arc_check', self._check_character_arc,
                draft_result=draft_result,
                character_outputs=character_outputs,
            )

            if progress_callback:
                progress_callback("review", 95, "人物弧光检查完成，读者体验评估中...")

            reader_experience_check = optional('reader_experience_check', self._evaluate_reader_experience, draft_result)
            author_preference_learning = optional('author_preference_learning', self._learn_author_preferences,
                draft_result=draft_result,
                style_polish=style_polish,
                reader_experience_check=reader_experience_check,
                chapter_request=chapter_request,
            )

            if progress_callback:
                progress_callback("review", 100, "审查完成")

            if progress_callback:
                progress_callback("finalizing", 0, "正在生成最终章节...")

            chapter.update({
                "status": ChapterStatus.COMPLETED.value,
                "planning": planning_result,
                "incomplete_steps": incomplete,
                "chief_editor_output": draft_result,
                "character_outputs": character_outputs,
                "conflict_output": conflict_result,
                "worldview_check": worldview_check,
                "timeline_check": timeline_check,
                "knowledge_permission_check": knowledge_permission_check,
                "foreshadowing_check": foreshadowing_check,
                "style_polish": style_polish,
                "length_adjustment": length_adjustment,
                "character_arc_check": character_arc_check,
                "reader_experience_check": reader_experience_check,
                "author_preference_learning": author_preference_learning,
                "title": draft_result.get("title", ""),
                "summary": draft_result.get("summary", ""),
                "scenes": draft_result.get("scenes", []),
                "draft_text": draft_result.get("draft_text", ""),
                "word_count": len(draft_result.get("draft_text", "")),
                "new_information": draft_result.get("new_information", []),
                "character_state_changes": draft_result.get("character_state_changes", []),
                "foreshadowing_changes": draft_result.get("foreshadowing_changes", []),
                "next_chapter_hook": draft_result.get("next_chapter_hook", ""),
                "narrative_state_update": draft_result.get("narrative_state_update"),
                "progress": 100,
                "progress_message": "章节生成完成",
            })

            # The task owner validates and atomically publishes the candidate
            # after the worker returns. A failed attempt must keep the old book.
            if not chapter.get('generation_task_id'):
                ChapterManager.save_chapter(chapter)

            ChapterManager.save_agent_log(chapter_id, {
                "stage": "planning",
                "content": json.dumps(planning_result, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "character_simulation",
                "content": json.dumps(character_outputs, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "conflict_push",
                "content": json.dumps(conflict_result, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "worldview_check",
                "content": json.dumps(worldview_check, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "timeline_check",
                "content": json.dumps(timeline_check, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "knowledge_permission_check",
                "content": json.dumps(knowledge_permission_check, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "foreshadowing_check",
                "content": json.dumps(foreshadowing_check, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "style_polish",
                "content": json.dumps(style_polish, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "length_adjustment",
                "content": json.dumps(length_adjustment, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "character_arc_check",
                "content": json.dumps(character_arc_check, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "reader_experience_check",
                "content": json.dumps(reader_experience_check, ensure_ascii=False)
            })
            ChapterManager.save_agent_log(chapter_id, {
                "stage": "author_preference_learning",
                "content": json.dumps(author_preference_learning, ensure_ascii=False)
            })

            ChapterManager.save_section_draft(chapter_id, "planning", json.dumps(planning_result, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "draft", draft_result.get("draft_text", ""))
            ChapterManager.save_section_draft(chapter_id, "worldview_check", json.dumps(worldview_check, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "timeline_check", json.dumps(timeline_check, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "knowledge_permission_check", json.dumps(knowledge_permission_check, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "foreshadowing_check", json.dumps(foreshadowing_check, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "style_polish", json.dumps(style_polish, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "length_adjustment", json.dumps(length_adjustment, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "character_arc_check", json.dumps(character_arc_check, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "reader_experience_check", json.dumps(reader_experience_check, ensure_ascii=False, indent=2))
            ChapterManager.save_section_draft(chapter_id, "author_preference_learning", json.dumps(author_preference_learning, ensure_ascii=False, indent=2))
            if not chapter.get('generation_task_id'):
                ChapterManager.save_structured_chapter_markdown(chapter_id, chapter)

            if progress_callback:
                progress_callback("finalizing", 100, "章节生成完成")

            return chapter

        except Exception as e:
            logger.error(f"章节生成失败: {str(e)}")
            logger.error(traceback.format_exc())
            raise

    @stage('planning')
    def _plan_chapter(self, chapter_number: int, chapter_request: Dict) -> Dict[str, Any]:
        """章节规划：拆解本章任务"""
        chapter_request = _prompt_request(chapter_request)
        request_str = json.dumps(chapter_request, ensure_ascii=False) if chapter_request else "无特定要求"

        target_words = self._target_chapter_word_count(chapter_request)
        prompt = f"""你是小说总编。本轮只做章节规划，不写正文，也不复述输入资料。
请根据当前剧情、人物的知情边界与作者目标安排 1 至 4 个场景。每个字段简短具体。

## 当前小说状态

### 世界观
{json.dumps(self.world, ensure_ascii=False, indent=2)}

### 主要角色
{self._summarize_characters()}

### 大纲
{json.dumps(self.outline, ensure_ascii=False, indent=2)}

### 已生成章节进度
{self._story_progression_text()}{self.passage_context}

### 当前叙事状态
{json.dumps(self.narrative_state, ensure_ascii=False, indent=2)}

## 本章要求（第 {chapter_number} 章）
{request_str}

## 连续创作硬约束
{self._continuation_rules(chapter_number)}

## 任务

作为总编，请规划第 {chapter_number} 章的内容。输出以下内容（必须用JSON格式）：

```json
{{
    "chapter_title": "章节标题",
    "chapter_goal": ["本章必须完成的目标1", "本章必须完成的目标2"],
    "scenes": [
        {{
            "title": "场景标题",
            "location": "场景地点",
            "characters": ["出场角色1", "出场角色2"],
            "goal": "场景目标",
            "conflict": "场景冲突",
            "result": "场景结果"
        }}
    ],
    "conflict_plan": {{
        "conflict_source": "冲突来源",
        "forced_chooser": "被迫做出选择的角色",
        "choice_a": "选择A",
        "choice_b": "选择B",
        "consequence": "选择后果"
    }},
    "emotional_arc": "本章情绪曲线",
    "expected_word_count": {target_words}
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": get_language_instruction()},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = {"chapter_title": f"第{chapter_number}章", "scenes": [], "chapter_goal": []}

        if not isinstance(response, dict):
            raise ValueError('章节规划格式无效')
        response['expected_word_count'] = target_words
        return response

    @stage('simulation')
    def _simulate_characters(self, planning: Dict, chapter_request: Dict) -> List[Dict]:
        """角色互动推演：让角色Agent根据人物卡行动"""
        appearing_characters = chapter_request.get('appearing_characters', [])
        if not appearing_characters:
            scenes = planning.get('scenes', [])
            for scene in scenes:
                appearing_characters.extend(scene.get('characters', []))
            appearing_characters = list(set(appearing_characters))

        relevant_characters = [c for c in self.characters if c.get('name') in appearing_characters] if appearing_characters else self.characters[:5]

        if not relevant_characters:
            return []

        character_cards = self._format_character_cards(relevant_characters)

        prompt = f"""你正在模拟小说角色在特定场景中的反应。

## 场景设定
{json.dumps(planning, ensure_ascii=False, indent=2)}

## 出场角色卡
{character_cards}

## 世界观背景
{json.dumps(self.world, ensure_ascii=False, indent=2)}

## 当前叙事状态
{json.dumps(self.narrative_state, ensure_ascii=False, indent=2)}

## 已生成章节进度
{self._story_progression_text()}

请为每个角色生成以下输出（必须用JSON格式）：

```json
{{"characters": [{{
    "character_name": "角色名",
    "actions": ["角色的行动1", "角色的行动2"],
    "dialogue": ["角色的对白1", "角色的对白2"],
    "inner_motivation": "角色内心真实动机",
    "next_tendency": "角色下一步倾向",
    "emotional_state": "角色当前情绪",
    "state_change": {{
        "before": "变化前状态",
        "after": "变化后状态",
        "reason": "变化原因"
    }}
}}]}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是一个角色扮演模拟器。只输出JSON格式的角色行动数据。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = []

        if isinstance(response, dict):
            response = response.get('characters', [])
        return [entry for entry in response if isinstance(entry, dict)] if isinstance(response, list) else []

    @stage('planning')
    def _push_conflict(self, planning: Dict, character_outputs: List[Dict],
                       chapter_request: Dict) -> Dict[str, Any]:
        """冲突推动：让冲突Agent注入张力和转折"""
        prompt = f"""你是剧情冲突推动者。
你的任务是让当前章节更有张力，但不能为了戏剧性破坏人物合理性和世界观。

## 当前场景规划
{json.dumps(planning, ensure_ascii=False, indent=2)}

## 角色反应
{json.dumps(character_outputs, ensure_ascii=False, indent=2)}

## 本章要求
{json.dumps(_prompt_request(chapter_request), ensure_ascii=False, indent=2)}

## 已生成章节进度
{self._story_progression_text()}

请提出3个冲突升级方案（必须用JSON格式）：

```json
{{
    "conflicts": [{{
        "source": "冲突源",
        "forced_chooser": "被迫做出选择的角色",
        "choice_a": "选择A及短期后果",
        "choice_b": "选择B及短期后果",
        "dramatic_score": 8,
        "plausibility_score": 7,
        "recommended": true,
        "reason": "推荐理由"
    }}],
    "recommended_conflict_index": 0,
    "overall_tension_level": "中高"
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是一个冲突设计专家。只输出JSON格式的冲突方案。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = {"conflicts": [], "recommended_conflict_index": 0, "overall_tension_level": "中"}

        return response

    def _draft_chapter(self, chapter_number: int, planning: Dict,
                       character_outputs: List[Dict], conflict_result: Dict,
                       chapter_request: Dict) -> Dict[str, Any]:
        """主笔生成章节草案"""
        target_words = self._target_chapter_word_count(chapter_request)
        chunk_threshold = int(getattr(Config, "NOVEL_CHAPTER_CHUNKED_WORD_THRESHOLD", 3200) or 0)
        strict_full_generation = bool(
            chapter_request.get("strict_full_chapter_generation")
            or chapter_request.get("disable_chunked_generation")
        )
        allow_chunked_fallback = not bool(
            chapter_request.get("strict_full_chapter_generation")
            or chapter_request.get("disable_chunked_fallback")
        )
        if chunk_threshold and target_words >= chunk_threshold and not strict_full_generation:
            logger.info(
                "章节目标字数达到分场景阈值，直接分场景生成: chapter=%s target_words=%s threshold=%s",
                chapter_number,
                target_words,
                chunk_threshold,
            )
            return self._draft_chapter_chunked(
                chapter_number=chapter_number,
                planning=planning,
                character_outputs=character_outputs,
                conflict_result=conflict_result,
                chapter_request=chapter_request,
            )

        style_config = self.style or {}
        style_instruction = self._build_style_instruction(style_config)

        prompt = f"""{CHIEF_EDITOR_SYSTEM_PROMPT}

## 写作风格要求
{style_instruction}

## 章节规划
{json.dumps(planning, ensure_ascii=False, indent=2)}

## 角色互动推演结果
{json.dumps(character_outputs, ensure_ascii=False, indent=2)}

## 冲突设计方案
{json.dumps(conflict_result, ensure_ascii=False, indent=2)}

## 本章要求（第 {chapter_number} 章）
{json.dumps(_prompt_request(chapter_request), ensure_ascii=False, indent=2)}

## 世界观
{json.dumps(self.world, ensure_ascii=False, indent=2)}

## 当前叙事状态
{json.dumps(self.narrative_state, ensure_ascii=False, indent=2)}

## 已生成章节进度
{self._story_progression_text()}{self.passage_context}

## 连续创作硬约束
{self._continuation_rules(chapter_number)}

请生成第 {chapter_number} 章的完整内容。必须用JSON格式输出：

```json
{{
    "title": "章节标题",
    "summary": "本章摘要（200字以内）",
    "scenes": [{{
        "title": "场景标题",
        "location": "场景地点",
        "characters": ["出场人物"],
        "goal": "场景目标",
        "conflict": "场景冲突",
        "result": "场景结果"
    }}],
    "draft_text": "正文草案（完整故事文本，{chapter_request.get('word_count', 3000)}字左右）",
    "new_information": ["本章新增信息1", "本章新增信息2"],
    "character_state_changes": [{{
        "character": "角色名",
        "before": "变化前状态",
        "after": "变化后状态",
        "reason": "变化原因"
    }}],
    "foreshadowing_changes": [{{
        "id": "clue_XXX",
        "content": "伏笔内容",
        "status": "planted|reinforced|paid_off|abandoned",
        "note": "说明"
    }}],
    "next_chapter_hook": "下一章钩子",
    "narrative_state_update": {{
        "character_states": [{{"name": "角色名", "current_goal": "...", "current_emotion": "...", "next_tendency": "..."}}],
        "relationships": {{"角色A": {{"角色B": "新关系"}}}},
        "foreshadowing": [{{"id": "clue_XXX", "content": "...", "status": "planted", "risk": "low"}}],
        "timeline": [{{"date": "...", "location": "...", "event": "...", "characters": ["..."], "cause_and_effect": "..."}}],
        "reader_known_facts": ["读者新知道的信息"],
        "world_state": {{}}
    }}
}}
```"""

        try:
            response = self.llm.chat_json(
                [
                    {"role": "system", "content": get_language_instruction()},
                    {"role": "user", "content": prompt},
                ],
                temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
                max_tokens=self._chapter_draft_max_tokens(),
            )
        except Exception as exc:
            if self._is_retryable_llm_timeout(exc) and allow_chunked_fallback:
                logger.warning(
                    "完整章节草案生成超时/连接失败，切换分场景生成: chapter=%s error=%s",
                    chapter_number,
                    exc,
                )
                with stage('writing', retry=True):
                    return self._draft_chapter_chunked(
                        chapter_number=chapter_number,
                        planning=planning,
                        character_outputs=character_outputs,
                        conflict_result=conflict_result,
                        chapter_request=chapter_request,
                    )
            if self._is_retryable_llm_timeout(exc) and not allow_chunked_fallback:
                logger.warning(
                    "完整章节草案生成超时/连接失败；本章已启用 strict_full_chapter_generation，拒绝降级分场景: chapter=%s error=%s",
                    chapter_number,
                    exc,
                )
            raise

        if isinstance(response, str):
            response = json.loads(response)
        return response

    def _polish_style(self, draft_result: Dict, chapter_number: int = 0) -> Dict[str, Any]:
        """独立文风润色 Agent：只统一语言风格，不改剧情骨架。"""
        draft_text = str(draft_result.get("draft_text") or "")
        if not draft_text:
            return {
                "polished_draft_text": "",
                "style_notes": ["草案正文为空，未执行润色"],
                "changed_summary": "未润色",
                "risk_level": "低",
                "applied": False,
            }

        if draft_result.get("chunked_generation"):
            return {
                "polished_draft_text": draft_text,
                "style_notes": ["分场景生成章节已跳过整章润色，避免上游代理超时"],
                "changed_summary": "分场景生成，保留拼接正文",
                "risk_level": "中",
                "applied": False,
            }

        style_instruction = self._build_style_instruction(self.style or {})
        preferences = self.author_preferences or {}

        prompt = f"""你是独立文风润色 Agent。
你的任务是统一语言、节奏、对白和描写密度；你不能改写剧情事件、不能改变角色决定、不能新增关键事实。
本轮最重要的目标：把艰涩、绕口、概念堆叠、因果跳跃的句子改成顺畅可读的商业小说正文。

## 写作风格要求
{style_instruction}

## 作者长期偏好
{json.dumps(preferences, ensure_ascii=False, indent=2)}

## 通顺度硬约束
- 优先保证读者一遍读懂：主语清楚、动作顺序清楚、因果关系清楚。
- 每段只承担一个主要动作、判断或信息点；超过三层修饰要拆句。
- 抽象机制必须落到可见动作或物件变化上，避免连续堆叠术语。
- 保留短句落点，但不得把所有句子都切碎；短句用于转折、判断和钩子。
- 对白要像人物在说话，不要像设定说明；解释设定时用动作、反应、误判带出。
- 不照搬任何参考作品原文、专名、桥段或标志性句子，只学习节奏、留白、对白推动和清朗可读性。

## 第 {chapter_number} 章草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式：
```json
{{
  "polished_draft_text": "润色后的完整正文；如风险较高则返回原文",
  "style_notes": ["本次统一了哪些风格点"],
  "changed_summary": "100字以内说明改动范围",
  "risk_level": "低|中|高",
  "applied": true
}}
```"""

        try:
            response = self.llm.chat_json(
                [
                    {"role": "system", "content": "你是小说文风润色 Agent。只输出JSON；保持剧情事实不变。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
                max_tokens=self._chapter_draft_max_tokens(),
            )
        except Exception as exc:
            if self._is_retryable_llm_timeout(exc):
                logger.warning("文风润色超时/连接失败，保留草案原文: chapter=%s error=%s", chapter_number, exc)
                return {
                    "polished_draft_text": draft_text,
                    "style_notes": ["文风润色因上游超时跳过，保留草案原文"],
                    "status": "incomplete",
                    "changed_summary": "润色跳过",
                    "risk_level": "中",
                    "applied": False,
                }
            raise

        response = _review_object(response)
        if (not isinstance(response.get('polished_draft_text'), str)
                or not isinstance(response.get('applied', True), bool)):
            raise ValueError('Invalid polished draft')
        polished = response['polished_draft_text'].strip()
        if not polished or len(polished) < max(20, int(len(draft_text) * 0.25)):
            response["polished_draft_text"] = draft_text
            response["applied"] = False
            response["changed_summary"] = response.get("changed_summary") or "润色输出过短，已保留原文。"
            response["risk_level"] = response.get("risk_level") or "中"
        else:
            response["applied"] = bool(response.get("applied", True))
            response["risk_level"] = response.get("risk_level") or "低"
        response.setdefault("style_notes", [])
        return response

    def _adjust_chapter_length(
        self,
        draft_result: Dict[str, Any],
        chapter_request: Dict[str, Any],
        chapter_number: int = 0,
    ) -> Dict[str, Any]:
        """整章长度归一：只压缩/微扩写正文，不改剧情骨架与状态元数据。"""
        draft_text = str(draft_result.get("draft_text") or "").strip()
        target_words = self._target_chapter_word_count(chapter_request)
        min_words = int(chapter_request.get("min_word_count") or max(440, target_words * 0.88))
        max_words = int(chapter_request.get("max_word_count") or max(min_words + 100, target_words * 1.18))
        current_len = len(draft_text)

        if not draft_text:
            return {
                "adjusted_draft_text": "",
                "changed_summary": "正文为空，未调整",
                "risk_level": "低",
                "applied": False,
                "before_length": current_len,
                "after_length": 0,
                "target_range": [min_words, max_words],
            }

        if min_words <= current_len <= max_words:
            return {
                "adjusted_draft_text": draft_text,
                "changed_summary": "正文长度已在目标区间内，未调整",
                "risk_level": "低",
                "applied": False,
                "before_length": current_len,
                "after_length": current_len,
                "target_range": [min_words, max_words],
            }

        # Avoid expanding very short failed outputs into plausible-looking content.
        if current_len < max(300, int(min_words * 0.45)):
            return {
                "adjusted_draft_text": draft_text,
                "changed_summary": "正文过短，疑似生成异常，未自动扩写",
                "risk_level": "高",
                "applied": False,
                "before_length": current_len,
                "after_length": current_len,
                "target_range": [min_words, max_words],
            }

        direction = "压缩" if current_len > max_words else "微扩写"
        prompt = f"""你是小说章节长度统筹编辑。
你的任务是对已经完成的整章正文做长度归一，不能改剧情骨架，不能新增关键事实，不能删除必须事件、伏笔、秘密边界和章末钩子。

## 调整目标
- 当前正文长度：{current_len}字左右
- 目标正文长度：{target_words}字左右
- 合格区间：{min_words}-{max_words}字
- 操作方向：{direction}

## 必须保留
- 章节标题、剧情因果、角色决定、冲突结果、已揭示/隐藏信息边界。
- 章末钩子的追读问题。
- 冷峻克制、压迫感、信息差误判、复利成长期待。

## 本章结构信息
{json.dumps({k: draft_result.get(k) for k in ('title', 'summary', 'scenes', 'new_information', 'next_chapter_hook')}, ensure_ascii=False, indent=2)}

## 原正文
{draft_text}

请输出JSON格式：
```json
{{
  "adjusted_draft_text": "调整后的完整正文，必须是整章连续文本，目标{target_words}字，严格落在{min_words}-{max_words}字之间",
  "changed_summary": "100字以内说明如何调整长度",
  "risk_level": "低|中|高",
  "applied": true
}}
```"""

        try:
            response = self.llm.chat_json(
                [
                    {"role": "system", "content": "你是小说章节长度统筹编辑。只输出JSON；保持剧情事实不变。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=min(Config.NOVEL_CHAPTER_AGENT_TEMPERATURE, 0.45),
                max_tokens=self._chapter_draft_max_tokens(),
            )
        except Exception as exc:
            logger.warning("章节长度调整失败，保留原文: chapter=%s error=%s", chapter_number, exc)
            return {
                "adjusted_draft_text": draft_text,
                "changed_summary": "长度调整失败，保留原文",
                "status": "incomplete",
                "risk_level": "中",
                "applied": False,
                "before_length": current_len,
                "after_length": current_len,
                "target_range": [min_words, max_words],
            }

        response = _review_object(response)
        if (not isinstance(response.get('adjusted_draft_text'), str)
                or not isinstance(response.get('applied', True), bool)):
            raise ValueError('Invalid length adjustment')
        adjusted = response['adjusted_draft_text'].strip()
        adjusted_len = len(adjusted)
        def outside(length):
            return max(0, min_words - length, length - max_words)

        if (not adjusted or adjusted_len < max(300, int(min_words * 0.65))
                or outside(adjusted_len) >= outside(current_len)):
            return {
                "adjusted_draft_text": draft_text,
                "changed_summary": "调整结果未改善篇幅或过短，保留原文",
                "risk_level": "中",
                "applied": False,
                "before_length": current_len,
                "after_length": current_len,
                "target_range": [min_words, max_words],
            }

        response["adjusted_draft_text"] = adjusted
        response["before_length"] = current_len
        response["after_length"] = adjusted_len
        response["target_range"] = [min_words, max_words]
        response["applied"] = bool(response.get("applied", True))
        response.setdefault("risk_level", "低" if min_words <= adjusted_len <= max_words else "中")
        response.setdefault("changed_summary", "已按整章连续文本调整长度。")
        return response

    @stage('review')
    def _check_character_arc(
        self,
        draft_result: Dict,
        character_outputs: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """人物弧光 Agent：检查成长阶段、OOC 和下一章人物推进。"""
        character_arc_state = []
        current_states = self.narrative_state.get("character_states", []) if isinstance(self.narrative_state, dict) else []
        for character in self.characters[:20]:
            name = character.get("name") or character.get("username") or character.get("character_name")
            if not name:
                continue
            matched_state = next((item for item in current_states if isinstance(item, dict) and item.get("name") == name), {})
            character_arc_state.append({
                "name": name,
                "role": character.get("role", ""),
                "belief": character.get("belief", ""),
                "flaw": character.get("flaw", ""),
                "arc": character.get("arc", ""),
                "arc_stage": character.get("arc_stage") or matched_state.get("arc_stage") or "",
                "current_goal": matched_state.get("current_goal") or character.get("public_goal", ""),
                "current_emotion": matched_state.get("current_emotion") or character.get("current_emotion", ""),
                "hidden_goal": character.get("hidden_goal", ""),
                "fear": character.get("fear", ""),
            })

        prompt = f"""你是人物弧光 Agent。
请检查本章是否推动了角色成长/堕落/关系变化，是否出现 OOC，是否和人物卡、当前状态矛盾。

## 人物弧光基线
{json.dumps(character_arc_state, ensure_ascii=False, indent=2)}

## 角色互动推演
{json.dumps(character_outputs or [], ensure_ascii=False, indent=2)}

## 章节草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式：
```json
{{
  "risk_level": "低|中|高",
  "passed": true,
  "arc_changes": [{{"character": "角色名", "from_stage": "原阶段", "to_stage": "新阶段", "evidence": "正文证据"}}],
  "ooc_risks": [{{"character": "角色名", "description": "疑似OOC", "suggestion": "修正建议"}}],
  "next_arc_suggestions": ["下一章人物弧光建议"],
  "summary": "整体判断"
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是人物弧光和OOC检查专家。只输出JSON格式检查结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        response = _review_object(response)
        if (response.get("status") == "incomplete"
                or response.get("risk_level") not in ("低", "中", "高")
                or not isinstance(response.get("passed"), bool)):
            raise ValueError("Invalid or incomplete character arc review")

        return {
            "risk_level": response["risk_level"],
            "passed": response["passed"],
            "arc_changes": response.get("arc_changes", []),
            "ooc_risks": response.get("ooc_risks", []),
            "next_arc_suggestions": response.get("next_arc_suggestions", []),
            "summary": response.get("summary") or response.get("overall_assessment") or "人物弧光检查完成",
        }

    @stage('review')
    def _evaluate_reader_experience(self, draft_result: Dict) -> Dict[str, Any]:
        """读者体验 Agent：评估钩子、张力、清晰度和阅读阻塞点。"""
        prompt = f"""你是读者体验 Agent。
请从普通读者角度评估章节草案：开头吸引力、冲突张力、信息清晰度、结尾追读动力、无聊段落和困惑点。

## 小说定位
类型：{self.project.get('genre', '')}
核心卖点：{self.project.get('core_hook', '')}
主题：{self.project.get('theme', '')}
目标读者：{self.project.get('audience', '')}

## 已生成章节进度
{self._story_progression_text()}

## 章节草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式：
```json
{{
  "hook_score": 8,
  "tension_score": 7,
  "clarity_score": 8,
  "payoff_score": 7,
  "risk_level": "低|中|高",
  "boring_segments": [{{"segment": "片段描述", "reason": "无聊原因", "suggestion": "压缩或改写建议"}}],
  "reader_questions": ["读者读完会追问的问题"],
  "suggestions": ["提升读者体验的建议"],
  "summary": "整体读感判断"
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是商业小说读者体验评估专家。只输出JSON格式评估结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        response = _review_object(response)
        if response.get("status") == "incomplete" or response.get("risk_level") not in ("低", "中", "高"):
            raise ValueError("Invalid or incomplete reader experience review")

        def score(key: str) -> int:
            value = response.get(key)
            if isinstance(value, str):
                value = float(value)
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            if type(value) is not int or not 0 <= value <= 10:
                raise ValueError(f"Invalid or missing {key}")
            return value

        return {
            "hook_score": score("hook_score"),
            "tension_score": score("tension_score"),
            "clarity_score": score("clarity_score"),
            "payoff_score": score("payoff_score"),
            "risk_level": response["risk_level"],
            "boring_segments": response.get("boring_segments", []),
            "reader_questions": response.get("reader_questions", []),
            "suggestions": response.get("suggestions", []),
            "summary": response.get("summary") or response.get("overall_assessment") or "读者体验评估完成",
        }

    @stage('review')
    def _learn_author_preferences(
        self,
        draft_result: Dict,
        style_polish: Dict,
        reader_experience_check: Dict,
        chapter_request: Dict,
    ) -> Dict[str, Any]:
        """作者偏好长期学习：生成低风险偏好建议，交由项目持久化。"""
        existing = self.author_preferences or {}
        prompt = f"""你是作者偏好学习 Agent。
请从作者本章输入、最终正文、文风润色记录和读者体验反馈里提取可复用的长期写作偏好。
只总结偏好，不要加入隐私、密钥、账号信息；不要覆盖作者明确禁用项。

## 既有作者偏好
{json.dumps(existing, ensure_ascii=False, indent=2)}

## 本章作者要求
{json.dumps(_prompt_request(chapter_request), ensure_ascii=False, indent=2)}

## 最终章节
{json.dumps({k: draft_result.get(k) for k in ('title', 'summary', 'draft_text', 'next_chapter_hook')}, ensure_ascii=False, indent=2)}

## 文风润色
{json.dumps(style_polish or {}, ensure_ascii=False, indent=2)}

## 读者体验
{json.dumps(reader_experience_check or {}, ensure_ascii=False, indent=2)}

请输出JSON格式：
```json
{{
  "learned_preferences": {{
    "style_likes": ["作者偏好的表达/节奏"],
    "style_dislikes": ["作者不想要的表达"],
    "plot_preferences": ["偏好的剧情推进方式"],
    "character_preferences": ["偏好的人物处理"],
    "revision_notes": ["下次生成要记住的修订习惯"]
  }},
  "evidence": ["来自本章的证据"],
  "confidence": 0.72,
  "summary": "本次学到什么"
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是作者偏好学习 Agent。只输出JSON；避免隐私和敏感信息。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        response = _review_object(response)

        learned = response.get('learned_preferences')
        if not isinstance(learned, dict) or response.get('status') == 'incomplete':
            raise ValueError('Invalid author preference report')
        try:
            confidence = float(response.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))
        return {
            "learned_preferences": learned,
            "evidence": response.get("evidence", []),
            "confidence": confidence,
            "summary": response.get("summary") or "作者偏好学习完成",
        }

    @stage('review')
    def _check_worldview(self, draft_result: Dict) -> Dict[str, Any]:
        """世界观校验Agent"""
        prompt = f"""你是世界观校验Agent（设定警察）。
请检查以下章节草案是否存在世界观冲突。

## 世界观设定
{json.dumps(self.world, ensure_ascii=False, indent=2)}

## 章节草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式的检查结果：

```json
{{
    "risk_level": "低|中|高",
    "issues": [{{
        "description": "冲突描述",
        "reason": "冲突原因",
        "suggestion": "修正建议"
    }}],
    "passed": true
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是世界观校验专家。只输出JSON格式的检查结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        return _review_object(response)

    @stage('review')
    def _check_foreshadowing(self, draft_result: Dict) -> Dict[str, Any]:
        """伏笔检查Agent"""
        existing_foreshadowing = self.narrative_state.get('foreshadowing', [])

        prompt = f"""你是伏笔检查员。
请检查当前章节的伏笔使用情况。

## 已有伏笔表
{json.dumps(existing_foreshadowing, ensure_ascii=False, indent=2)}

## 章节草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式的检查结果：

```json
{{
    "new_foreshadowing": ["新增的伏笔"],
    "reinforced_foreshadowing": ["强化的旧伏笔ID或描述"],
    "should_payoff": ["应该回收但未回收的伏笔"],
    "too_obvious": ["过于明显的伏笔"],
    "too_hidden": ["过于隐蔽的伏笔"],
    "logic_holes": ["逻辑漏洞"],
    "overall_assessment": "整体评价"
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是伏笔检查专家。只输出JSON格式的检查结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        return _review_object(response)

    @stage('review')
    def _check_timeline(self, draft_result: Dict) -> Dict[str, Any]:
        """时间线检查Agent：检查事件顺序、移动、因果和同时发生事项。"""
        existing_timeline = self.narrative_state.get('timeline', [])
        draft_timeline = (draft_result.get('narrative_state_update') or {}).get('timeline', [])

        prompt = f"""你是小说时间线检查 Agent。
请检查当前章节是否存在时间顺序、地点移动、因果链、年龄/季节/日期或并行支线冲突。

## 既有时间线
{json.dumps(existing_timeline, ensure_ascii=False, indent=2)}

## 本章新增时间线
{json.dumps(draft_timeline, ensure_ascii=False, indent=2)}

## 章节规划
{json.dumps(self.chapter_plan, ensure_ascii=False, indent=2)}

## 章节草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式：
```json
{{
  "risk_level": "低|中|高",
  "passed": true,
  "timeline_risks": [{{"description": "风险", "reason": "原因", "suggestion": "建议"}}],
  "causal_chain": ["本章关键因果1"],
  "suggestions": ["修正建议"]
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是小说时间线检查专家。只输出JSON格式检查结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        return _review_object(response)

    @stage('review')
    def _check_knowledge_permissions(
        self,
        draft_result: Dict,
        character_outputs: List[Dict],
        chapter_request: Dict,
    ) -> Dict[str, Any]:
        """知识权限检查Agent：防止角色知道 forbidden_knowledge 或提前剧透。"""
        character_knowledge = []
        for character in self.characters[:20]:
            character_knowledge.append({
                "name": character.get("name"),
                "known_facts": character.get("known_facts", []),
                "forbidden_knowledge": character.get("forbidden_knowledge", []),
                "secret": character.get("secret", ""),
                "hidden_goal": character.get("hidden_goal", ""),
            })

        prompt = f"""你是小说知识权限检查 Agent。
请判断章节草案中是否出现角色越权知情、提前剧透、错误暴露秘密或让角色说出不该知道的信息。

## 角色知识权限
{json.dumps(character_knowledge, ensure_ascii=False, indent=2)}

## 作者已确认的前文事实（未列出的角色不可默认知情）
{self.memory}

## 本章允许揭示的信息
{json.dumps(chapter_request.get('secrets_to_reveal', []), ensure_ascii=False, indent=2)}

## 本章必须隐藏的信息
{json.dumps(chapter_request.get('secrets_to_hide', []), ensure_ascii=False, indent=2)}

## 角色互动输出
{json.dumps(character_outputs, ensure_ascii=False, indent=2)}

## 章节草案
{json.dumps(draft_result, ensure_ascii=False, indent=2)}

请输出JSON格式：
```json
{{
  "risk_level": "低|中|高",
  "passed": true,
  "permission_violations": [{{
    "character": "角色名",
    "forbidden_fact": "不该知道/不该说出的信息",
    "evidence": "草案中的证据",
    "suggestion": "如何改写"
  }}],
  "premature_reveals": ["提前暴露的信息"],
  "safe_reveals": ["本章合理揭示的信息"],
  "suggestions": ["修正建议"]
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是小说知识权限和剧透控制专家。只输出JSON格式检查结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        return _review_object(response)

    @stage('chat')
    def chat(self, message: str, chat_history: List[Dict] = None,
             agent_type: str = "chief_editor") -> Dict[str, Any]:
        """与总编Agent对话"""
        system_prompt = CHIEF_EDITOR_SYSTEM_PROMPT
        character_context = None

        if agent_type == "worldview_checker":
            system_prompt = "你是世界观校验Agent。你的职责是检查设定冲突、力量体系、社会结构、技术水平、历史背景、地点/组织/规则是否一致。"
        elif agent_type == "foreshadowing_checker":
            system_prompt = "你是伏笔检查Agent。你的职责是记录新增伏笔、判断伏笔是否太明显或太隐蔽、检查旧伏笔是否有回收机会。"
        elif agent_type == "character" or agent_type.startswith("character_"):
            char_name = "角色"
            char_card = ""
            selected_character_name = None
            if agent_type.startswith("character_"):
                selected_character_name = agent_type[len("character_"):]

            if self.characters:
                char = self.characters[0]
                if selected_character_name:
                    matched = next(
                        (
                            item for item in self.characters
                            if item.get('name') == selected_character_name
                            or item.get('username') == selected_character_name
                            or item.get('character_name') == selected_character_name
                        ),
                        None,
                    )
                    if not matched:
                        raise ValueError('Unknown character')
                    char = matched
                char_name = char.get('name') or char.get('username') or char.get('character_name') or '角色'
                # Role play gets only this speaker's traits and confirmed knowledge,
                # never the editor's global plot, other cards, or future state.
                traits = ('name', 'personality', 'speech_style', 'speaking_style', 'voice', 'tone')
                char_card = json.dumps({k: char[k] for k in traits if k in char}, ensure_ascii=False)
            character_context = continuity.context_for_chapter(
                self.project_id, self.chapter_request.get('chapter_number'), character=char_name)
            system_prompt = f"你正在扮演角色：{char_name}。\n你只能根据该角色已知信息、性格、目标、恐惧和关系行动。\n你不能替作者解释剧情，也不能知道角色不知道的事实。\n\n角色卡：\n{char_card}"
        elif agent_type == "conflict_pusher":
            system_prompt = "你是剧情冲突推动者。你的任务是让当前章节更有张力，但不能为了戏剧性破坏人物合理性和世界观。"

        context = self._build_context() if character_context is None else character_context
        full_system = f"{system_prompt}\n\n## 当前小说状态\n{context}"

        messages = []
        if chat_history:
            for msg in chat_history[-10:]:
                messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})

        messages.append({"role": "user", "content": message})

        response = self.llm.chat(
            messages=[
                {"role": "system", "content": full_system},
                *messages,
            ],
            temperature=getattr(Config, 'NOVEL_CHAPTER_AGENT_TEMPERATURE', 0.7),
        )

        return {
            "response": response,
            "agent_type": agent_type,
        }

    @stage('branch')
    def simulate_branch(self, simulation_request: Dict) -> Dict[str, Any]:
        """剧情推演（§6.3 推演级输入）"""
        context = self._build_context()

        prompt = f"""{CHIEF_EDITOR_SYSTEM_PROMPT}

你现在是剧情推演专家。根据假设条件，推演剧情可能的发展路径。

## 当前小说状态
{context}

## 推演问题
{simulation_request.get('question', '')}

## 当前叙事状态
{json.dumps(self.narrative_state, ensure_ascii=False, indent=2)}

## 注入变量
{json.dumps(simulation_request.get('variables_to_inject', []), ensure_ascii=False)}

请推演 {simulation_request.get('simulation_rounds', 3)} 条剧情分支，用JSON格式输出：

```json
{{
    "question": "推演问题",
    "branches": [{{
        "name": "分支名",
        "short_term_result": "短期结果",
        "long_term_result": "长期结果",
        "advantage": "优点",
        "risk": "风险",
        "dramatic_score": 8,
        "plausibility_score": 7,
        "recommended": true,
        "reason": "推荐理由"
    }}],
    "recommended_branch": "推荐的分支名",
    "recommendation_reason": "推荐理由"
}}
```"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": get_language_instruction()},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHAPTER_AGENT_TEMPERATURE,
        )

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = {"question": simulation_request.get('question', ''), "branches": [], "recommended_branch": ""}

        return response

    def _build_context(self) -> str:
        """构建用于LLM的上下文信息"""
        if self.story_progression is None:
            self._prepare_context()
        parts = []
        if self.memory:
            parts.append('### 作者已确认的前文事实（按角色区分）\n' + self.memory)

        if self.world:
            parts.append(f"### 世界观\n{json.dumps(self.world, ensure_ascii=False, indent=2)}")

        if self.characters:
            parts.append(f"### 角色\n{self._summarize_characters()}")

        if self.outline:
            parts.append(f"### 大纲\n{json.dumps(self.outline, ensure_ascii=False, indent=2)}")

        if self.style:
            parts.append(f"### 风格要求\n{json.dumps(self.style, ensure_ascii=False, indent=2)}")

        if self.narrative_config:
            parts.append(f"### 叙事配置\n{json.dumps(self.narrative_config, ensure_ascii=False, indent=2)}")

        if self.chapter_plan:
            parts.append(f"### 章节规划\n{json.dumps(self.chapter_plan, ensure_ascii=False, indent=2)}")

        if self.story_progression:
            parts.append(f"### 已生成章节进度\n{json.dumps(self.story_progression, ensure_ascii=False, indent=2)}")

        if self.narrative_state and any(self.narrative_state.values()):
            parts.append(f"### 叙事状态\n{json.dumps(self.narrative_state, ensure_ascii=False, indent=2)}")

        if self.zep_tools:
            try:
                search_result = self.zep_tools.quick_search(
                    self.graph_id,
                    query="故事关键信息 角色关系 世界设定",
                    limit=10
                )
                if search_result and hasattr(search_result, 'facts'):
                    facts_text = "\n".join([f"- {f.fact}" for f in search_result.facts[:10]])
                    parts.append(f"### 知识图谱相关信息\n{facts_text}")
            except Exception:
                pass

        return "\n\n".join(parts)

    def _summarize_characters(self) -> str:
        summaries = []
        for c in self.characters[:10]:
            summary = f"- {c.get('name', '未知')}"
            if c.get('role'):
                summary += f" ({c.get('role')})"
            if c.get('public_goal'):
                summary += f": 目标={c.get('public_goal')}"
            if c.get('hidden_goal'):
                summary += f", 隐藏目标={c.get('hidden_goal')}"
            if c.get('fear'):
                summary += f", 恐惧={c.get('fear')}"
            if c.get('secret'):
                summary += f", 秘密={c.get('secret')}"
            summaries.append(summary)
        return "\n".join(summaries)

    def _format_character_cards(self, characters: List[Dict]) -> str:
        cards = []
        for c in characters:
            cards.append(json.dumps(c, ensure_ascii=False, indent=2))
        return "\n\n---\n\n".join(cards)

    def _build_style_instruction(self, style: Dict) -> str:
        parts = []
        if style.get('narrative_person'):
            parts.append(f"叙事视角：{style['narrative_person']}")
        if style.get('sentence_style'):
            parts.append(f"句式：{style['sentence_style']}")
        if style.get('tone'):
            parts.append(f"整体基调：{style['tone']}")
        if style.get('pacing'):
            parts.append(f"节奏：{style['pacing']}")
        if style.get('dialogue_density'):
            parts.append(f"对白密度：{style['dialogue_density']}")
        if style.get('description_density'):
            parts.append(f"描写密度：{style['description_density']}")
        if style.get('dialogue_style'):
            parts.append(f"对白风格：{style['dialogue_style']}")
        if style.get('reference_style_profile'):
            parts.append(f"参考风格画像（只学习抽象技法，不复刻原文）：\n{style['reference_style_profile']}")
        if style.get('prose_style_bible'):
            parts.append(f"项目级文风圣经：\n{style['prose_style_bible']}")
        if style.get('fluency_rules'):
            parts.append(f"通顺度硬规则：\n" + "\n".join(f"- {item}" for item in style['fluency_rules']))
        if style.get('rhythm_rules'):
            parts.append(f"句式节奏规则：\n" + "\n".join(f"- {item}" for item in style['rhythm_rules']))
        if style.get('imitation_policy'):
            parts.append(f"参考边界：{style['imitation_policy']}")
        if style.get('forbidden_style'):
            parts.append(f"禁用表达：{', '.join(style['forbidden_style'])}")
        if style.get('reference_excerpt'):
            parts.append(f"参考样章：\n{style['reference_excerpt']}")
        return "\n".join(parts) if parts else "无特殊风格要求"
