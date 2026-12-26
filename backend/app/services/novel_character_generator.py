"""
小说角色卡生成器

从知识图谱实体生成小说角色卡（非OASIS社交平台Profile）
角色卡字段参考改造方案 §5.4 角色扮演Agent

与OasisProfileGenerator的关键区别：
- 输出格式是小说角色卡而非社交媒体Profile
- 包含角色内在属性（恐惧、秘密、信念、弧光等）
- 包含知识权限管理（已知信息 vs 禁止知道的信息）
- 包含人际关系映射
"""

import json
from typing import Dict, Any, List, Optional
from datetime import datetime

from ..config import Config
from ..utils.llm_client import LLMClient
from ..utils.logger import get_logger

logger = get_logger('fateloom.novel_character_generator')


class NovelCharacterGenerator:

    def __init__(self, graph_id: str = ""):
        self.graph_id = graph_id
        self.llm = LLMClient(
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            model=Config.LLM_MODEL_NAME,
        )

    def generate_from_entities(self, entities: List[Dict],
                                style_config: Optional[Dict] = None,
                                novel_context: str = "") -> List[Dict]:
        if not entities:
            logger.warning("没有实体可供角色卡生成")
            return []

        characters = []
        for i, entity in enumerate(entities):
            try:
                character = self._generate_single_character(
                    entity=entity,
                    style_config=style_config or {},
                    novel_context=novel_context,
                    all_entities=entities,
                )
                if character:
                    characters.append(character)
                    logger.info(f"角色卡生成完成: {character.get('name', f'角色{i+1}')} ({i+1}/{len(entities)})")
            except Exception as e:
                logger.error(f"角色卡生成失败 (实体 {entity.get('name', i)}): {str(e)}")
                fallback = self._generate_rule_based_character(entity)
                characters.append(fallback)

        return characters

    def _generate_single_character(self, entity: Dict, style_config: Dict,
                                      novel_context: str, all_entities: List[Dict]) -> Optional[Dict]:
        entity_name = entity.get('name', '未知角色')
        entity_type = self._determine_entity_type(entity)
        entity_summary = entity.get('summary', '')
        entity_attributes = entity.get('attributes', {})

        other_entities_summary = self._summarize_other_entities(entity, all_entities)

        prompt = f"""你是一个小说角色设计专家。请根据以下信息创建一个详细的小说角色卡。

## 小说类型与风格
{json.dumps(style_config, ensure_ascii=False, indent=2) if style_config else '无特殊风格要求'}

## 小说背景
{novel_context if novel_context else '未提供'}

## 实体信息
名称: {entity_name}
类型: {entity_type}
简介: {entity_summary}
属性: {json.dumps(entity_attributes, ensure_ascii=False, indent=2)}

## 其他相关角色/实体
{other_entities_summary}

请生成完整的小说角色卡。必须用JSON格式输出：

```json
{{
    "name": "角色名",
    "identity": "身份（如：投资公司分析师、大学生、幕后主使）",
    "role": "主角/反派/配角/龙套",
    "public_goal": "表层目标（这个角色公开追求什么）",
    "hidden_goal": "隐藏目标（这个角色暗中追求什么，其他角色不知道）",
    "fear": "最大恐惧（这个角色最害怕什么）",
    "secret": "秘密（这个角色隐瞒了什么）",
    "belief": "核心信念（这个角色深信什么）",
    "flaw": "缺陷（这个角色的性格弱点）",
    "arc": "人物弧光（这个角色会如何成长或变化）",
    "speech_style": "说话风格（简短描述语言特征）",
    "relationship": {{
        "其他角色名1": "信任/敌意/暧昧/利用/陌生",
        "其他角色名2": "信任/敌意/暧昧/利用/陌生"
    }},
    "known_facts": ["该角色已知的信息1", "该角色已知的信息2"],
    "forbidden_knowledge": ["该角色不能知道的信息1"],
    "current_emotion": "当前情绪状态",
    "arc_stage": "抗拒/动摇/选择/代价/重生"
}}
```

注意：
1. 角色卡必须服务于小说叙事，不是真实人物分析
2. 隐藏目标和秘密要制造叙事张力
3. 关系映射要体现冲突潜力
4. 说话风格要与世界观匹配
5. 知识权限要合理（不能让角色知道不该知道的事）"""

        response = self.llm.chat_json(
            [
                {"role": "system", "content": "你是一个小说角色设计专家。只输出JSON格式的角色卡数据。"},
                {"role": "user", "content": prompt},
            ],
            temperature=Config.NOVEL_CHARACTER_GENERATOR_TEMPERATURE,
        )

        if isinstance(response, str):
            try:
                response = json.loads(response)
            except json.JSONDecodeError:
                return None

        if isinstance(response, dict):
            if not response.get('name'):
                response['name'] = entity_name
            response['source_entity_uuid'] = entity.get('uuid')
            response['source_entity_type'] = entity_type
            return response

        return None

    def _generate_rule_based_character(self, entity: Dict) -> Dict:
        name = entity.get('name', '未知角色')
        entity_type = self._determine_entity_type(entity)

        return {
            "name": name,
            "identity": entity.get('summary', '').split('。')[0] if entity.get('summary') else f"{entity_type}",
            "role": "配角",
            "public_goal": "",
            "hidden_goal": "",
            "fear": "",
            "secret": "",
            "belief": "",
            "flaw": "",
            "arc": "",
            "speech_style": "",
            "relationship": {},
            "known_facts": [],
            "forbidden_knowledge": [],
            "current_emotion": "",
            "arc_stage": "抗拒",
            "source_entity_uuid": entity.get('uuid'),
            "source_entity_type": entity_type,
        }

    def _determine_entity_type(self, entity: Dict) -> str:
        labels = entity.get('labels', [])
        if isinstance(labels, str):
            labels = [labels]

        priority_types = [
            'Person', 'Character', 'Figure', '人物', '角色',
            'Organization', 'Organisation', 'Organization', '组织', '势力',
            'Location', 'Place', '地点', '城市', 'Country', '国家',
            'Event', '事件',
        ]

        for pt in priority_types:
            for label in labels:
                if pt.lower() in label.lower():
                    return pt

        if 'Company' in labels or '公司' in str(labels):
            return 'Organization'
        if 'University' in labels or '大学' in str(labels):
            return 'Organization'

        return labels[0] if labels else 'Entity'

    def _summarize_other_entities(self, current_entity: Dict, all_entities: List[Dict]) -> str:
        current_name = current_entity.get('name', '')
        summaries = []
        for e in all_entities[:15]:
            name = e.get('name', '未知')
            if name == current_name:
                continue
            summary = e.get('summary', '')
            entity_type = self._determine_entity_type(e)
            summaries.append(f"- {name} ({entity_type}): {summary[:100]}")

        return "\n".join(summaries) if summaries else "无其他角色信息"
