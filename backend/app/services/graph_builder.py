"""
图谱构建服务
接口2：本地化构建知识图谱（不依赖 Zep Cloud）
"""

import os
import threading
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass

from ..config import Config
from ..models.task import TaskManager, TaskStatus
from .text_processor import TextProcessor
from .local_graph_store import LocalGraphStore
from ..utils.locale import t, get_locale, set_locale


@dataclass
class GraphInfo:
    """图谱信息"""
    graph_id: str
    node_count: int
    edge_count: int
    entity_types: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "graph_id": self.graph_id,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "entity_types": self.entity_types,
        }


class GraphBuilderService:
    """
    本地图谱构建服务。

    保留原 GraphBuilderService 的公开方法，避免上层 API 大改；内部改用
    LocalGraphStore 以 JSON 文件保存图谱和检索数据。
    """

    def __init__(self, api_key: Optional[str] = None):
        # api_key 参数仅为兼容旧调用；本地模式不使用 Zep key。
        self.api_key = api_key
        self.store = LocalGraphStore()
        self.task_manager = TaskManager()

    def build_graph_async(
        self,
        text: str,
        ontology: Dict[str, Any],
        graph_name: str = "FateLoom Graph",
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        batch_size: int = 10
    ) -> str:
        """异步构建本地图谱。"""
        task_id = self.task_manager.create_task(
            task_type="graph_build",
            metadata={
                "graph_name": graph_name,
                "chunk_size": chunk_size,
                "text_length": len(text),
                "backend": "local_json",
            }
        )
        current_locale = get_locale()
        thread = threading.Thread(
            target=self._build_graph_worker,
            args=(task_id, text, ontology, graph_name, chunk_size, chunk_overlap, batch_size, current_locale),
            daemon=True,
        )
        thread.start()
        return task_id

    def _build_graph_worker(
        self,
        task_id: str,
        text: str,
        ontology: Dict[str, Any],
        graph_name: str,
        chunk_size: int,
        chunk_overlap: int,
        batch_size: int,
        locale: str = 'zh'
    ):
        set_locale(locale)
        try:
            self.task_manager.update_task(
                task_id,
                status=TaskStatus.PROCESSING,
                progress=5,
                message=t('progress.startBuildingGraph')
            )
            graph_id = self.create_graph(graph_name)
            self.task_manager.update_task(task_id, progress=10, message=t('progress.graphCreated', graphId=graph_id))
            self.set_ontology(graph_id, ontology)
            self.task_manager.update_task(task_id, progress=15, message=t('progress.ontologySet'))

            chunks = TextProcessor.split_text(text, chunk_size, chunk_overlap)
            total_chunks = len(chunks)
            self.task_manager.update_task(task_id, progress=20, message=t('progress.textSplit', count=total_chunks))

            episodes = self.add_text_batches(
                graph_id,
                chunks,
                batch_size,
                lambda msg, prog: self.task_manager.update_task(
                    task_id,
                    progress=20 + int(prog * 0.7),
                    message=msg,
                )
            )

            self.task_manager.update_task(task_id, progress=95, message=t('progress.fetchingGraphInfo'))
            graph_info = self._get_graph_info(graph_id)
            self.task_manager.complete_task(task_id, {
                "graph_id": graph_id,
                "graph_info": graph_info.to_dict(),
                "chunks_processed": total_chunks,
                "episodes": episodes,
                "backend": "local_json",
            })
        except Exception as e:
            import traceback
            self.task_manager.fail_task(task_id, f"{str(e)}\n{traceback.format_exc()}")

    def create_graph(self, name: str) -> str:
        """创建本地图谱（公开方法）。"""
        return self.store.create_graph(name=name, description="FateLoom Local Knowledge Graph")

    def set_ontology(self, graph_id: str, ontology: Dict[str, Any]):
        """保存图谱本体（公开方法）。"""
        self.store.set_ontology(graph_id, ontology or {})

    def add_text_batches(
        self,
        graph_id: str,
        chunks: List[str],
        batch_size: int = 10,
        progress_callback: Optional[Callable] = None
    ) -> List[str]:
        """分批添加文本到本地图谱，返回 episode uuid 列表。"""
        return self.store.add_text_batches(graph_id, chunks, batch_size, progress_callback)

    def _wait_for_episodes(
        self,
        episode_uuids: List[str],
        progress_callback: Optional[Callable] = None,
        timeout: int = 600
    ):
        """本地处理是同步完成的，保留方法兼容旧流程。"""
        self.store.wait_for_episodes(episode_uuids, progress_callback, timeout)

    def _get_graph_info(self, graph_id: str) -> GraphInfo:
        graph_data = self.store.get_graph_data(graph_id)
        entity_types = set()
        for node in graph_data.get("nodes", []):
            for label in node.get("labels", []):
                if label not in ["Entity", "Node"]:
                    entity_types.add(label)
        return GraphInfo(
            graph_id=graph_id,
            node_count=graph_data.get("node_count", 0),
            edge_count=graph_data.get("edge_count", 0),
            entity_types=sorted(entity_types),
        )

    def get_graph_data(self, graph_id: str) -> Dict[str, Any]:
        """获取完整本地图谱数据。"""
        return self.store.get_graph_data(graph_id)

    def delete_graph(self, graph_id: str):
        """删除本地图谱。"""
        self.store.delete_graph(graph_id)
