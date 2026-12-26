"""
叙事配置生成器

从小说项目数据生成章节/叙事配置（替代模拟配置生成器）
生成内容包含：章节规划、叙事节奏、出场角色配置等

参考改造方案 §4.2.3 将「现实种子材料」替换为「小说种子材料」
"""

import json
from typing import Dict, Any, List, Optional
from datetime import datetime

from ..config import Config
from ..utils.llm_client import LLMClient
from ..utils.logger import get_logger
from ..utils.locale import get_language_instruction

logger = get_logger('fateloom.narrative_config_generator')


class NarrativeConfigGenerator:

    def __init__(self, graph_id: str = "", project_id: str = ""):
        self.graph_id = graph_id
        self.project_id = project_id

        self.llm = LLMClient(
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            model=Config.LLM_MODEL_NAME,
        )

    def generate_config(self, project_id: str = "",
                       novel_requirement: str = "",
                       document_text: str = "",
                       characters: Optional[List[Dict]] = None,
                       world: Optional[Dict] = None,
                       outline: Optional[Dict] = None,
                       style: Optional[Dict] = None,
                       narrative_state: Optional[Dict] = None,
                       chapter_number: int = 1,
                       chapter_request: Optional[Dict] = None) -> Dict[str, Any]:
        if not project_id and not self.project_id:
            raise ValueError("需要project_id")
        project_id = project_id or self.project_id

        if characters is None:
            characters = []
        if world is None:
            world = {}
        if outline is None:
            outline = {}
        if style is None:
            style = {}
        if narrative_state is None:
            narrative_state = {}
        if chapter_request is None:
            chapter_request = {}

        context = self._build_novel_context(
            characters, world, outline, style, narrative_state, novel_requirement, document_text
        )

        narrative_config = self._generate_narrative_config(
            context, chapter_number, chapter_request
        )

        chapter_plan = self._generate_chapter_plan(
            narrative_config, context, chapter_number, chapter_request
        )

        characters_config = self._generate_characters_config(
            characters, narrative_config, chapter_request
        )

        result = {
            "narrative_config": narrative_config,
            "chapter_plan": chapter_plan,
            "characters_config": characters_config,
            "project_id": project_id,
            "graph_id": self.graph_id,
            "chapter_number": chapter_number,
            "generated_at": datetime.now().isoformat(),
        }

        logger.info(f"叙事配置生成完成: project_id={project_id}, chapter={chapter_number}")
        return result

    def _build_novel_context(self, characters: List[Dict], world: Dict,
                              outline: Dict, style: Dict,
                              narrative_state: Dict, novel_requirement: str,
                              document_text: str) -> str:
        parts = []

        if novel_requirement:
            parts.append(f"## 创作需求\n{novel_requirement}")

        if world:
            parts.append(f"## 世界观设定\n{json.dumps(world, ensure_ascii=False, indent=2)}")

        if characters:
            char_summaries = []
            for c in characters[:15]:
                s = f"- {c.get('name', '未知')}"
                if c.get('role'): s += f" ({c.get('role')})"
                if c.get('public_goal'): s += f": 目标={c.get('public_goal')}"
                if c.get('hidden_goal'): s += f", 隐藏目标={c.get('hidden_goal')}"
                if c.get('fear'): s += f", 恐惧={c.get('fear')}"
                char_summaries.append(s)
            parts.append(f"## 主要角色\n" + "\n".join(char_summaries))

        if outline:
            parts.append(f"## 大纲\n{json.dumps(outline, ensure_ascii=False, indent=2)}")

        if style:
            style_parts = []
            for k, v in style.items():
                if v and k != 'reference_excerpt':
                    style_parts.append(f"{k}: {v}")
            if style_parts:
                parts.append(f"## 风格要求\n" + "\n".join(style_parts))
            if style.get('reference_excerpt'):
                parts.append(f"## 参考样章\n{style['reference_excerpt']}")

        if narrative_state and any(narrative_state.values()):
            parts.append(f"## 当前叙事状态\n{json.dumps(narrative_state, ensure_ascii=False, indent=2)}")

        if document_text and len(document_text) > 200:
            parts.append(f"## 原始材料摘要\n{document_text[:3000]}...")

        return "\n\n".join(parts)

    def _generate_narrative_config(self, context: str, chapter_number: int,
                                   chapter_request: Dict) -> Dict[str, Any]:
        prompt = f"""你是一个小说叙事配置专家。请根据以下小说信息，为第 {chapter_number} 章生成叙事配置。

{context}

## 本章特殊要求
{json.dumps(chapter_request, ensure_ascii=False, indent=2) if chapter_request else "无特殊要求"}

请生成叙事配置（必须用JSON格式输出）：

```json
{{
    "pacing": {{
        "overall_pace": "快/中/慢",
        "opening_intensity": 7,
        "climax_intensity": 9,
        "closing_intensity": 5,
        "tension_curve": "上升-高潮-回落/持续上升/波动上升",
        "description_density": "低/中/高",
        "dialogue_ratio": 0.6,
        "scene_count": 3,
        "target_word_count": 3000
    }},
    "conflict_config": {{
        "primary_conflict_type": "目标冲突/价值观冲突/信息不对称/利益冲突/情感冲突/道德困境/外部危机/时间压力",
        "conflict_escalation": "渐升/突发/波浪/阶梯",
        "resolution_type": "暂时缓解/部分解决/恶化/悬念",
        "forced_choice_characters": ["角色1"]
    }},
    "emotional_arc": {{
        "opening_emotion": "平静",
        "midpoint_emotion": "紧张",
        "climax_emotion": "震惊",
        "closing_emotion": "悬念",
        "reader_target_emotion": "表面平静，暗流涌动"
    }},
    "information_control": {{
        "secrets_to_reveal": ["可以揭示的信息1"],
        "secrets_to_hide": ["不能揭示的信息1"],
        "misinformation": ["可以设置的误导"],
        "reader_knowledge_level": "低于角色/与角色同步/高于角色"
    }},
    "foreshadowing_plan": {{
        "new_foreshadowing": ["本章要新增的伏笔"],
        "reinforce_foreshadowing": ["要强化的旧伏笔ID或描述"],
        "payoff_foreshadowing": ["要回收的旧伏笔ID或描述"]
    }},
    "ending_hook": {{
        "type": "悬念/转折/伏笔/情感钩子/问题钩子",
        "content": "本章结尾钩子内容",
        "next_chapter_hint": "下一章大致方向"
    }}
}}
```"""

        response = self.llm.chat_json([
            {"role": "system", "content": get_language_instruction() + "\n你是一个小说叙事配置专家。只输出JSON格式的配置数据。"},
            {"role": "user", "content": prompt},
        ])

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = {
                    "pacing": {"overall_pace": "中", "scene_count": 3, "target_word_count": 3000},
                    "conflict_config": {"primary_conflict_type": "目标冲突"},
                    "emotional_arc": {"opening_emotion": "平静", "closing_emotion": "悬念"},
                    "ending_hook": {"type": "悬念", "content": ""},
                }

        return response

    def _generate_chapter_plan(self, narrative_config: Dict, context: str,
                               chapter_number: int, chapter_request: Dict) -> Dict[str, Any]:
        prompt = f"""你是一个小说章节规划专家。请根据叙事配置和小说信息，为第 {chapter_number} 章生成详细的章节规划。

## 叙事配置
{json.dumps(narrative_config, ensure_ascii=False, indent=2)}

## 小说信息
{context}

## 本章要求
{json.dumps(chapter_request, ensure_ascii=False, indent=2) if chapter_request else "无特殊要求"}

请生成章节规划（必须用JSON格式输出）：

```json
{{
    "chapter_title_hint": "章节标题提示",
    "chapter_goals": ["本章必须完成的目标1", "本章必须完成的目标2"],
    "scenes": [{{
        "sequence": 1,
        "title": "场景标题",
        "location": "场景地点",
        "time": "场景时间",
        "characters": ["出场角色1", "出场角色2"],
        "goal": "场景目标",
        "conflict": "场景冲突",
        "emotion": "场景情绪",
        "result": "场景结果",
        "word_count_hint": 800
    }}],
    "key_events": ["必须发生的事件1", "必须发生的事件2"],
    "chapter_summary_hint": "本章摘要提示（50字以内）"
}}
```"""

        response = self.llm.chat_json([
            {"role": "system", "content": get_language_instruction() + "\n你是一个小说章节规划专家。只输出JSON格式的规划数据。"},
            {"role": "user", "content": prompt},
        ])

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = {
                    "chapter_title_hint": f"第{chapter_number}章",
                    "chapter_goals": [],
                    "scenes": [],
                    "key_events": [],
                    "chapter_summary_hint": ""
                }

        return response

    def _generate_characters_config(self, characters: List[Dict],
                                     narrative_config: Dict,
                                     chapter_request: Dict) -> List[Dict]:
        appearing = chapter_request.get('appearing_characters', [])
        relevant = [c for c in characters if c.get('name') in appearing] if appearing else characters[:8]

        if not relevant:
            return []

        prompt = f"""你是一个小说角色配置专家。请根据角色信息和叙事配置，生成每个出场角色的章节配置。

## 角色信息
{json.dumps(relevant, ensure_ascii=False, indent=2)}

## 叙事配置
{json.dumps(narrative_config, ensure_ascii=False, indent=2)}

请为每个角色生成章节配置（必须用 JSON 对象的 characters 数组输出）：

```json
{{"characters": [{{
    "character_name": "角色名",
    "chapter_goal": "本章目标",
    "emotional_arc": "情绪变化曲线",
    "dialogue_style": "本章对话风格提示",
    "key_action": "本章关键行动",
    "secret_to_reveal": "本章是否揭示秘密",
    "relationship_change": "本章关系变化",
    "appearance_priority": "主要/次要/背景"
}}]}}
```"""

        response = self.llm.chat_json([
            {"role": "system", "content": "你是一个小说角色配置专家。只输出JSON格式的配置数据。"},
            {"role": "user", "content": prompt},
        ])

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                response = []

        if isinstance(response, dict):
            response = response.get('characters', [])
        return [entry for entry in response if isinstance(entry, dict)] if isinstance(response, list) else []
