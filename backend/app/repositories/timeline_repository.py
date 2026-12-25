"""SQL libraries use one transactional timeline. The legacy file adapter
retains the previous optional PostgreSQL mirror for existing installations.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from ..models.novel_project import NovelProjectManager
from ..services.longform_timeline_store import LongformTimelineStore
from .. import writing_store as library
from ..writing_store import atomic_write_json
from ..utils.logger import get_logger


logger = get_logger("fateloom.repositories.timeline")


class TimelineRepository:
    """Keep event projections and search entries in the selected store."""

    def append_chapter_events(
        self,
        project_id: str,
        chapter: dict[str, Any],
        timeline_events: list[Any],
    ) -> list[dict[str, Any]]:
        chapter_id = str(chapter.get("chapter_id") or "")
        normalized_events = self._normalize_chapter_events(chapter=chapter, timeline_events=timeline_events)

        if library.current:
            with library.transaction():
                self._replace_chapter_events_file(project_id, chapter_id, normalized_events)
            return normalized_events
        self._replace_chapter_events_file(
            project_id=project_id,
            chapter_id=chapter_id,
            normalized_events=normalized_events,
        )
        self._replace_chapter_events_postgres(
            project_id=project_id,
            chapter_id=chapter_id,
            normalized_events=normalized_events,
        )
        return normalized_events

    def get_project_events(self, project_id: str) -> list[dict[str, Any]]:
        if library.current:
            return self._read_file_events(project_id)
        try:
            postgres_events = LongformTimelineStore.fetch_project_events(project_id)
            if postgres_events:
                return postgres_events
        except Exception as exc:
            logger.warning(f"读取 PostgreSQL 时间线失败，回退文件存储: {exc}")

        return self._read_file_events(project_id)

    @classmethod
    def replace_state(cls, project_id, events):
        """Restore the timeline and its search terms in the same transaction as the state."""
        normalized = [event for item in events if (event := cls._coerce_event_payload(item))]
        atomic_write_json(cls._timeline_db_path(project_id), normalized)

    @classmethod
    def _timeline_db_path(cls, project_id: str) -> str:
        return os.path.join(
            NovelProjectManager._get_state_dir(project_id),
            "longform",
            "timeline_db.json",
        )

    @classmethod
    def _read_file_events(cls, project_id: str) -> list[dict[str, Any]]:
        db_path = cls._timeline_db_path(project_id)
        if library.current:
            stored = library.current.get(library.current.key(db_path))
            return json.loads(stored) if stored is not None else []
        if not os.path.exists(db_path):
            return []

        try:
            with open(db_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            logger.warning(f"读取文件时间线失败，返回空列表: {exc}")
            return []

        if not isinstance(data, list):
            return []
        return [item for item in data if isinstance(item, dict)]

    @classmethod
    def _replace_chapter_events_file(
        cls,
        project_id: str,
        chapter_id: str,
        normalized_events: list[dict[str, Any]],
    ) -> None:
        existing = cls._read_file_events(project_id)
        filtered = [
            item for item in existing
            if not (isinstance(item, dict) and item.get("chapter_id") == chapter_id)
        ]
        filtered.extend(normalized_events)
        filtered.sort(key=cls._event_sort_key)

        db_path = cls._timeline_db_path(project_id)
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        atomic_write_json(db_path, filtered)

    @staticmethod
    def _replace_chapter_events_postgres(
        project_id: str,
        chapter_id: str,
        normalized_events: list[dict[str, Any]],
    ) -> bool:
        try:
            return LongformTimelineStore.replace_chapter_events(project_id, chapter_id, normalized_events)
        except Exception as exc:
            logger.warning(f"写入 PostgreSQL 时间线失败，已保留文件兜底: {exc}")
            return False

    @classmethod
    def _normalize_chapter_events(
        cls,
        chapter: dict[str, Any],
        timeline_events: list[Any],
    ) -> list[dict[str, Any]]:
        chapter_id = str(chapter.get("chapter_id") or "")
        chapter_number = chapter.get("chapter_number")
        chapter_title = str(chapter.get("title") or "")
        created_at = datetime.now().isoformat()

        normalized_events: list[dict[str, Any]] = []
        for index, event in enumerate(timeline_events or [], 1):
            event_payload = cls._coerce_event_payload(event)
            if event_payload is None:
                continue

            event_payload.setdefault(
                "event",
                event_payload.get("description") or event_payload.get("summary") or "",
            )

            normalized_events.append({
                **event_payload,
                "event_id": str(event_payload.get("event_id") or f"{chapter_id}_{index:03d}"),
                "chapter_id": chapter_id,
                "chapter_number": chapter_number,
                "chapter_title": chapter_title,
                "event_index": cls._safe_int(event_payload.get("event_index"), index),
                "created_at": str(event_payload.get("created_at") or created_at),
            })

        return normalized_events

    @staticmethod
    def _coerce_event_payload(event: Any) -> dict[str, Any] | None:
        if isinstance(event, str):
            return {"event": event}
        if isinstance(event, dict):
            return dict(event)
        return None

    @classmethod
    def _event_sort_key(cls, item: dict[str, Any]) -> tuple[int, int, str]:
        return (
            cls._safe_int(item.get("chapter_number"), 0),
            cls._safe_int(item.get("event_index"), 0),
            str(item.get("event_id") or ""),
        )

    @staticmethod
    def _safe_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
