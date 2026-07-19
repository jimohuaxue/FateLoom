"""Repository layer for storage boundaries.

当前实现先委托文件型 Manager，后续可在不撕 API 的情况下替换为 PostgreSQL 实现。
"""

from .novel_project_repository import NovelProjectRepository
from .chapter_repository import ChapterRepository
from .checkpoint_repository import CheckpointRepository
from .timeline_repository import TimelineRepository

__all__ = [
    "NovelProjectRepository",
    "ChapterRepository",
    "CheckpointRepository",
    "TimelineRepository",
]
