"""
本地知识图谱存储与检索服务。

这个模块替代原先的 Zep Cloud 运行时依赖：
- 图谱、节点、边都以 JSON 文件持久化在 backend/uploads/local_graphs/
- 使用 LLM 从文本块中抽取实体和关系
- 对外保持与原 GraphBuilder / ZepEntityReader / ZepTools 需要的字段结构兼容
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..config import Config
from ..utils.llm_client import LLMClient
from ..utils.logger import get_logger
from ..utils.locale import get_language_instruction

logger = get_logger('fateloom.local_graph')


@dataclass
class LocalGraphNode:
    """本地图谱节点。"""

    uuid: str
    name: str
    labels: List[str] = field(default_factory=lambda: ["Entity"])
    summary: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uuid": self.uuid,
            "name": self.name,
            "labels": self.labels,
            "summary": self.summary,
            "attributes": self.attributes,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LocalGraphNode":
        return cls(
            uuid=str(data.get("uuid") or data.get("uuid_") or ""),
            name=str(data.get("name") or ""),
            labels=list(data.get("labels") or ["Entity"]),
            summary=str(data.get("summary") or ""),
            attributes=dict(data.get("attributes") or {}),
            created_at=str(data.get("created_at") or datetime.now().isoformat()),
        )


@dataclass
class LocalGraphEdge:
    """本地图谱边。"""

    uuid: str
    name: str
    fact: str
    source_node_uuid: str
    target_node_uuid: str
    attributes: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    valid_at: Optional[str] = None
    invalid_at: Optional[str] = None
    expired_at: Optional[str] = None
    episodes: List[str] = field(default_factory=list)

    def to_dict(self, node_map: Optional[Dict[str, LocalGraphNode]] = None) -> Dict[str, Any]:
        node_map = node_map or {}
        source = node_map.get(self.source_node_uuid)
        target = node_map.get(self.target_node_uuid)
        return {
            "uuid": self.uuid,
            "name": self.name,
            "fact": self.fact,
            "fact_type": self.name,
            "source_node_uuid": self.source_node_uuid,
            "target_node_uuid": self.target_node_uuid,
            "source_node_name": source.name if source else "",
            "target_node_name": target.name if target else "",
            "attributes": self.attributes,
            "created_at": self.created_at,
            "valid_at": self.valid_at,
            "invalid_at": self.invalid_at,
            "expired_at": self.expired_at,
            "episodes": self.episodes,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LocalGraphEdge":
        return cls(
            uuid=str(data.get("uuid") or data.get("uuid_") or ""),
            name=str(data.get("name") or data.get("fact_type") or "RELATED_TO"),
            fact=str(data.get("fact") or ""),
            source_node_uuid=str(data.get("source_node_uuid") or ""),
            target_node_uuid=str(data.get("target_node_uuid") or ""),
            attributes=dict(data.get("attributes") or {}),
            created_at=str(data.get("created_at") or datetime.now().isoformat()),
            valid_at=data.get("valid_at"),
            invalid_at=data.get("invalid_at"),
            expired_at=data.get("expired_at"),
            episodes=list(data.get("episodes") or data.get("episode_ids") or []),
        )


class LocalGraphStore:
    """JSON 文件本地图谱存储。"""

    GRAPH_DIR = Config.LOCAL_GRAPH_DIR or os.path.join(Config.UPLOAD_FOLDER, 'local_graphs')
    DEFAULT_EXTRACT_BATCH_CHARS = Config.LOCAL_GRAPH_EXTRACT_BATCH_CHARS
    MAX_LLM_CHUNKS = Config.LOCAL_GRAPH_MAX_LLM_CHUNKS

    @property
    def extract_batch_chars(self) -> int:
        return int(getattr(Config, 'LOCAL_GRAPH_EXTRACT_BATCH_CHARS', self.DEFAULT_EXTRACT_BATCH_CHARS))

    @property
    def max_llm_chunks(self) -> int:
        return int(getattr(Config, 'LOCAL_GRAPH_MAX_LLM_CHUNKS', self.MAX_LLM_CHUNKS))

    @property
    def graph_dir(self) -> str:
        return Config.LOCAL_GRAPH_DIR or self.GRAPH_DIR

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self._llm_client = llm_client
        os.makedirs(self.graph_dir, exist_ok=True)

    @property
    def llm_client(self) -> LLMClient:
        """延迟初始化 LLM；只有实体/关系抽取时才需要 API Key。"""
        if self._llm_client is None:
            self._llm_client = LLMClient()
        return self._llm_client

    # ---------- 文件与基础 CRUD ----------

    def graph_path(self, graph_id: str) -> str:
        return os.path.join(self.graph_dir, f'{graph_id}.json')

    def create_graph(self, name: str, description: str = "FateLoom Local Graph") -> str:
        graph_id = f"local_{uuid.uuid4().hex[:16]}"
        data = {
            "graph_id": graph_id,
            "name": name,
            "description": description,
            "backend": "local_json",
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "ontology": {},
            "episodes": [],
            "nodes": [],
            "edges": [],
        }
        self._save_graph(data)
        return graph_id

    def delete_graph(self, graph_id: str) -> None:
        path = self.graph_path(graph_id)
        if os.path.exists(path):
            os.remove(path)

    def set_ontology(self, graph_id: str, ontology: Dict[str, Any]) -> None:
        data = self._load_graph(graph_id)
        data["ontology"] = ontology or {}
        data["updated_at"] = datetime.now().isoformat()
        self._save_graph(data)

    def add_text_batches(
        self,
        graph_id: str,
        chunks: List[str],
        batch_size: int = 3,
        progress_callback: Optional[callable] = None,
    ) -> List[str]:
        """抽取文本块中的实体关系并写入本地图谱。"""
        if not chunks:
            return []

        data = self._load_graph(graph_id)
        ontology = data.get("ontology") or {}
        episode_ids: List[str] = []
        total = len(chunks)
        processed_for_llm = 0

        for start in range(0, total, batch_size):
            batch = chunks[start:start + batch_size]
            batch_num = start // batch_size + 1
            total_batches = (total + batch_size - 1) // batch_size
            if progress_callback:
                progress_callback(f"本地抽取第 {batch_num}/{total_batches} 批，共 {len(batch)} 个文本块", (start + len(batch)) / total)

            combined = "\n\n---\n\n".join(batch)
            episode_id = f"episode_{uuid.uuid4().hex[:16]}"
            data.setdefault("episodes", []).append({
                "uuid": episode_id,
                "type": "text",
                "data": combined,
                "created_at": datetime.now().isoformat(),
                "processed": True,
            })
            episode_ids.append(episode_id)

            if processed_for_llm >= self.max_llm_chunks:
                logger.info("本地图谱 LLM 抽取达到上限 LOCAL_GRAPH_MAX_LLM_CHUNKS=%s，后续文本仅保存为 episode", self.max_llm_chunks)
                continue

            extraction = self._extract_graph_items(combined[:self.extract_batch_chars], ontology)
            self._merge_extraction(data, extraction, episode_id)
            processed_for_llm += len(batch)

        # 极端情况下 LLM 没抽出任何实体，至少基于本体和文本生成一些兜底节点
        if not data.get("nodes"):
            logger.warning("本地图谱未抽取到节点，使用规则兜底抽取")
            fallback = self._rule_based_extract("\n".join(chunks[:5]), ontology)
            self._merge_extraction(data, fallback, episode_ids[0] if episode_ids else None)

        data["updated_at"] = datetime.now().isoformat()
        self._save_graph(data)
        return episode_ids

    def add_activity_text(self, graph_id: str, text: str, source: str = "simulation") -> str:
        """将模拟活动作为本地 episode 并增量抽取。"""
        data = self._load_graph(graph_id)
        episode_id = f"episode_{uuid.uuid4().hex[:16]}"
        data.setdefault("episodes", []).append({
            "uuid": episode_id,
            "type": "activity",
            "source": source,
            "data": text,
            "created_at": datetime.now().isoformat(),
            "processed": True,
        })
        try:
            extraction = self._extract_graph_items(text[:self.extract_batch_chars], data.get("ontology") or {})
            self._merge_extraction(data, extraction, episode_id)
        except Exception as exc:
            logger.warning("本地活动抽取失败，仅保存 episode: %s", exc)
        data["updated_at"] = datetime.now().isoformat()
        self._save_graph(data)
        return episode_id

    def wait_for_episodes(self, episode_uuids: List[str], progress_callback: Optional[callable] = None, timeout: int = 600) -> None:
        if progress_callback:
            progress_callback(f"本地图谱处理完成: {len(episode_uuids)} 个文本批次", 1.0)

    def get_graph_data(self, graph_id: str) -> Dict[str, Any]:
        data = self._load_graph(graph_id)
        nodes = [LocalGraphNode.from_dict(n) for n in data.get("nodes", [])]
        node_map = {n.uuid: n for n in nodes}
        edges = [LocalGraphEdge.from_dict(e) for e in data.get("edges", [])]
        return {
            "graph_id": graph_id,
            "backend": data.get("backend", "local_json"),
            "name": data.get("name", ""),
            "nodes": [n.to_dict() for n in nodes],
            "edges": [e.to_dict(node_map) for e in edges],
            "node_count": len(nodes),
            "edge_count": len(edges),
        }

    def get_all_nodes(self, graph_id: str) -> List[Dict[str, Any]]:
        return self.get_graph_data(graph_id)["nodes"]

    def get_all_edges(self, graph_id: str) -> List[Dict[str, Any]]:
        return self.get_graph_data(graph_id)["edges"]

    def get_node(self, graph_id: str, node_uuid: str) -> Optional[Dict[str, Any]]:
        for node in self.get_all_nodes(graph_id):
            if node.get("uuid") == node_uuid:
                return node
        return None

    def get_node_edges(self, graph_id: str, node_uuid: str) -> List[Dict[str, Any]]:
        return [
            e for e in self.get_all_edges(graph_id)
            if e.get("source_node_uuid") == node_uuid or e.get("target_node_uuid") == node_uuid
        ]

    def search_graph(self, graph_id: str, query: str, limit: int = 10, scope: str = "edges") -> Dict[str, Any]:
        graph = self.get_graph_data(graph_id)
        query_lower = (query or "").lower()
        keywords = self._keywords(query)

        def score_text(text: str) -> int:
            if not text:
                return 0
            text_lower = text.lower()
            score = 0
            if query_lower and query_lower in text_lower:
                score += 100
            for kw in keywords:
                if kw in text_lower:
                    score += 10
            # 中文/无空格场景：按字符片段弱匹配
            if score == 0 and query_lower:
                for token in self._char_ngrams(query_lower):
                    if token in text_lower:
                        score += 2
            return score

        facts: List[str] = []
        edges: List[Dict[str, Any]] = []
        nodes: List[Dict[str, Any]] = []

        if scope in ("edges", "both"):
            scored_edges: List[Tuple[int, Dict[str, Any]]] = []
            for edge in graph["edges"]:
                text = " ".join([
                    str(edge.get("name", "")), str(edge.get("fact", "")),
                    str(edge.get("source_node_name", "")), str(edge.get("target_node_name", "")),
                ])
                score = score_text(text)
                if score > 0:
                    scored_edges.append((score, edge))
            scored_edges.sort(key=lambda item: item[0], reverse=True)
            edges = [e for _, e in scored_edges[:limit]]
            facts = [e.get("fact", "") for e in edges if e.get("fact")]

        if scope in ("nodes", "both") or (not facts and scope == "edges"):
            scored_nodes: List[Tuple[int, Dict[str, Any]]] = []
            for node in graph["nodes"]:
                text = " ".join([
                    str(node.get("name", "")), str(node.get("summary", "")),
                    " ".join(node.get("labels") or []), json.dumps(node.get("attributes") or {}, ensure_ascii=False),
                ])
                score = score_text(text)
                if score > 0:
                    scored_nodes.append((score, node))
            scored_nodes.sort(key=lambda item: item[0], reverse=True)
            nodes = [n for _, n in scored_nodes[:limit]]
            for node in nodes:
                if node.get("summary"):
                    facts.append(f"[{node.get('name')}]: {node.get('summary')}")

        # 搜索无结果时，返回前几条关系/节点，保证报告阶段有上下文可用
        if not facts:
            if graph["edges"]:
                edges = graph["edges"][:limit]
                facts = [e.get("fact", "") for e in edges if e.get("fact")]
            else:
                nodes = graph["nodes"][:limit]
                facts = [f"[{n.get('name')}]: {n.get('summary', '')}" for n in nodes]

        return {"facts": facts[:limit], "edges": edges[:limit], "nodes": nodes[:limit], "query": query, "total_count": len(facts[:limit])}

    # ---------- 内部抽取与合并 ----------

    def _load_graph(self, graph_id: str) -> Dict[str, Any]:
        path = self.graph_path(graph_id)
        if not os.path.exists(path):
            raise FileNotFoundError(f"本地图谱不存在: {graph_id}")
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _save_graph(self, data: Dict[str, Any]) -> None:
        graph_id = data.get("graph_id")
        if not graph_id:
            raise ValueError("graph_id 不能为空")
        os.makedirs(self.graph_dir, exist_ok=True)
        tmp = self.graph_path(graph_id) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.graph_path(graph_id))

    def _extract_graph_items(self, text: str, ontology: Dict[str, Any]) -> Dict[str, Any]:
        if not text.strip():
            return {"nodes": [], "edges": []}

        entity_types = [e.get("name", "Entity") for e in ontology.get("entity_types", [])]
        edge_types = [e.get("name", "RELATED_TO") for e in ontology.get("edge_types", [])]
        if not entity_types:
            entity_types = ["Person", "Organization", "Event", "Location", "Entity"]
        if not edge_types:
            edge_types = ["RELATED_TO"]

        system_prompt = f"""你是本地知识图谱抽取器。请从文本中抽取具体实体和关系，输出合法 JSON，不要输出其他内容。

约束：
1. 实体必须是文本中的具体人物、组织、地点、事件、物品、群体或可行动主体，不要抽象概念。
2. labels 必须包含 "Entity" 和一个最合适的类型。优先使用这些实体类型：{entity_types}
3. 关系 name 优先使用这些关系类型：{edge_types}
4. 每个实体都要有简短 summary。关系 fact 必须是可读的事实句。
5. 最多输出 25 个节点、40 条边。

输出格式：
{{"nodes":[{{"name":"实体名","labels":["Entity","类型"],"summary":"摘要","attributes":{{}}}}],"edges":[{{"source":"实体名","target":"实体名","name":"关系类型","fact":"事实句","attributes":{{}}}}]}}

{get_language_instruction()}"""
        user_prompt = f"""本体定义：
{json.dumps(ontology, ensure_ascii=False)[:4000]}

待抽取文本：
{text}"""

        try:
            result = self.llm_client.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                max_tokens=4096,
            )
            if not isinstance(result, dict):
                raise ValueError("LLM extraction result is not dict")
            return self._normalize_extraction(result, entity_types, edge_types)
        except Exception as exc:
            logger.warning("LLM 本地图谱抽取失败，使用规则兜底: %s", exc)
            return self._rule_based_extract(text, ontology)

    def _normalize_extraction(self, result: Dict[str, Any], entity_types: List[str], edge_types: List[str]) -> Dict[str, Any]:
        nodes = []
        seen_names: Set[str] = set()
        valid_entity_types = set(entity_types)

        for raw in result.get("nodes", [])[:40]:
            if not isinstance(raw, dict):
                continue
            name = self._clean_name(raw.get("name"))
            if not name or name in seen_names:
                continue
            labels = raw.get("labels") or ["Entity"]
            if isinstance(labels, str):
                labels = [labels]
            labels = [str(l).strip() for l in labels if str(l).strip()]
            labels = ["Entity"] + [l for l in labels if l != "Entity"]
            if len(labels) == 1:
                inferred = str(raw.get("type") or raw.get("entity_type") or "Entity")
                labels.append(inferred if inferred in valid_entity_types else (entity_types[0] if entity_types else "Entity"))
            nodes.append({
                "name": name,
                "labels": labels[:3],
                "summary": str(raw.get("summary") or raw.get("description") or "")[:1000],
                "attributes": raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {},
            })
            seen_names.add(name)

        node_names = {n["name"] for n in nodes}
        edges = []
        for raw in result.get("edges", [])[:60]:
            if not isinstance(raw, dict):
                continue
            source = self._clean_name(raw.get("source") or raw.get("source_name") or raw.get("from"))
            target = self._clean_name(raw.get("target") or raw.get("target_name") or raw.get("to"))
            if not source or not target or source == target:
                continue
            if source not in node_names:
                nodes.append({"name": source, "labels": ["Entity", entity_types[-1] if entity_types else "Entity"], "summary": "", "attributes": {}})
                node_names.add(source)
            if target not in node_names:
                nodes.append({"name": target, "labels": ["Entity", entity_types[-1] if entity_types else "Entity"], "summary": "", "attributes": {}})
                node_names.add(target)
            name = str(raw.get("name") or raw.get("relation") or "RELATED_TO").strip() or "RELATED_TO"
            name = self._normalize_relation_name(name)
            fact = str(raw.get("fact") or f"{source} {name} {target}").strip()
            edges.append({
                "source": source,
                "target": target,
                "name": name,
                "fact": fact,
                "attributes": raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {},
            })
        return {"nodes": nodes[:35], "edges": edges[:80]}

    def _rule_based_extract(self, text: str, ontology: Dict[str, Any]) -> Dict[str, Any]:
        entity_types = [e.get("name", "Entity") for e in ontology.get("entity_types", [])] or ["Entity"]
        default_type = next((t for t in entity_types if t not in ("Person", "Organization")), entity_types[0])
        candidates: List[str] = []

        # 中文书名号/引号/专名、英文连续大写开头词组、较长中文名词片段
        patterns = [
            r'[「《]([^」》]{2,30})[」》]',
            r'([A-Z][A-Za-z0-9_]*(?:\s+[A-Z][A-Za-z0-9_]*){0,3})',
            r'([\u4e00-\u9fff]{2,12}(?:大学|学院|公司|集团|政府|部门|机构|组织|协会|媒体|日报|医院|学校|平台|事件|计划|项目|城市|王国|帝国|教团|商会|军团|角色|人物)?)',
        ]
        for pat in patterns:
            for m in re.finditer(pat, text):
                name = self._clean_name(m.group(1))
                if name and not self._is_bad_entity_name(name) and name not in candidates:
                    candidates.append(name)
                if len(candidates) >= 20:
                    break
            if len(candidates) >= 20:
                break

        nodes = [{"name": name, "labels": ["Entity", default_type], "summary": self._context_snippet(text, name), "attributes": {}} for name in candidates[:20]]
        edges = []
        for a, b in zip(candidates, candidates[1:]):
            if a != b:
                edges.append({"source": a, "target": b, "name": "RELATED_TO", "fact": f"{a} 与 {b} 在材料中共同出现。", "attributes": {}})
        return {"nodes": nodes, "edges": edges}

    def _merge_extraction(self, data: Dict[str, Any], extraction: Dict[str, Any], episode_id: Optional[str]) -> None:
        node_by_norm: Dict[str, Dict[str, Any]] = {self._norm_name(n.get("name")): n for n in data.get("nodes", [])}
        uuid_by_norm: Dict[str, str] = {self._norm_name(n.get("name")): n.get("uuid") for n in data.get("nodes", [])}

        for node in extraction.get("nodes", []):
            name = self._clean_name(node.get("name"))
            if not name:
                continue
            key = self._norm_name(name)
            labels = node.get("labels") or ["Entity"]
            if isinstance(labels, str):
                labels = [labels]
            labels = ["Entity"] + [str(l) for l in labels if str(l) and str(l) != "Entity"]
            if key in node_by_norm:
                existing = node_by_norm[key]
                merged_labels = list(dict.fromkeys((existing.get("labels") or []) + labels))
                existing["labels"] = merged_labels
                if node.get("summary") and len(str(node.get("summary"))) > len(str(existing.get("summary") or "")):
                    existing["summary"] = str(node.get("summary"))
                existing_attrs = existing.setdefault("attributes", {})
                existing_attrs.update(node.get("attributes") or {})
            else:
                node_uuid = f"node_{uuid.uuid4().hex[:16]}"
                item = LocalGraphNode(
                    uuid=node_uuid,
                    name=name,
                    labels=labels,
                    summary=str(node.get("summary") or ""),
                    attributes=node.get("attributes") or {},
                ).to_dict()
                data.setdefault("nodes", []).append(item)
                node_by_norm[key] = item
                uuid_by_norm[key] = node_uuid

        edge_keys = {
            (e.get("source_node_uuid"), e.get("target_node_uuid"), e.get("name"), e.get("fact"))
            for e in data.get("edges", [])
        }
        def ensure_node(name: str) -> str:
            key = self._norm_name(name)
            if key in uuid_by_norm:
                return uuid_by_norm[key]
            node_uuid = f"node_{uuid.uuid4().hex[:16]}"
            item = LocalGraphNode(
                uuid=node_uuid,
                name=name,
                labels=["Entity"],
                summary="",
                attributes={},
            ).to_dict()
            data.setdefault("nodes", []).append(item)
            node_by_norm[key] = item
            uuid_by_norm[key] = node_uuid
            return node_uuid

        for edge in extraction.get("edges", []):
            source = self._clean_name(edge.get("source"))
            target = self._clean_name(edge.get("target"))
            if not source or not target or source == target:
                continue
            source_uuid = ensure_node(source)
            target_uuid = ensure_node(target)

            name = self._normalize_relation_name(edge.get("name") or "RELATED_TO")
            fact = str(edge.get("fact") or f"{source} {name} {target}").strip()
            edge_key = (source_uuid, target_uuid, name, fact)
            if edge_key in edge_keys:
                continue
            data.setdefault("edges", []).append(LocalGraphEdge(
                uuid=f"edge_{uuid.uuid4().hex[:16]}",
                name=name,
                fact=fact,
                source_node_uuid=source_uuid,
                target_node_uuid=target_uuid,
                attributes=edge.get("attributes") or {},
                episodes=[episode_id] if episode_id else [],
            ).to_dict())
            edge_keys.add(edge_key)

    @staticmethod
    def _norm_name(name: Any) -> str:
        return re.sub(r'\s+', '', str(name or '').strip()).lower()

    @staticmethod
    def _clean_name(name: Any) -> str:
        text = str(name or '').strip()
        text = re.sub(r'^[\s"“”‘’\'`「」《》()（）\[\]【】]+|[\s"“”‘’\'`「」《》()（）\[\]【】,，.。:：;；]+$', '', text)
        return text[:80]

    @staticmethod
    def _normalize_relation_name(name: Any) -> str:
        text = str(name or 'RELATED_TO').strip()
        text = re.sub(r'[^0-9A-Za-z_\u4e00-\u9fff]+', '_', text).strip('_')
        if re.search(r'[\u4e00-\u9fff]', text):
            return text
        return text.upper() if text else 'RELATED_TO'

    @staticmethod
    def _is_bad_entity_name(name: str) -> bool:
        if len(name) < 2 or len(name) > 40:
            return True
        bad = {'这是', '因此', '但是', '如果', '因为', '所以', '一个', '没有', '进行', '相关', '包括', '以及'}
        return name in bad or name.isdigit()

    @staticmethod
    def _keywords(query: str) -> List[str]:
        q = (query or '').lower()
        return [w for w in re.split(r'[\s,，。；;:：、/\\|]+', q) if len(w) > 1]

    @staticmethod
    def _char_ngrams(text: str) -> Iterable[str]:
        compact = re.sub(r'\s+', '', text)
        for size in (4, 3, 2):
            for i in range(0, max(len(compact) - size + 1, 0)):
                yield compact[i:i + size]

    @staticmethod
    def _context_snippet(text: str, name: str, radius: int = 80) -> str:
        idx = text.find(name)
        if idx < 0:
            return ""
        start = max(0, idx - radius)
        end = min(len(text), idx + len(name) + radius)
        return text[start:end].replace('\n', ' ').strip()
