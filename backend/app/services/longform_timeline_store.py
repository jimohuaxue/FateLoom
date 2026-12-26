"""
长篇时间线存储层

支持 PostgreSQL 优先、文件型 JSON 兜底的双写模式：
- Docker / 部署环境可通过 TIMELINE_DATABASE_URL 接入 PostgreSQL
- 本地开发或无数据库时自动回退到文件存储
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ..config import Config
from ..utils.logger import get_logger

logger = get_logger("fateloom.longform_timeline")

try:  # pragma: no cover - optional runtime dependency
    import psycopg2  # type: ignore
    from psycopg2.extras import Json  # type: ignore
except Exception:  # pragma: no cover - fallback path
    psycopg2 = None
    Json = None


class LongformTimelineStore:
    """PostgreSQL-backed timeline event store."""

    TABLE_NAME = "novel_timeline_events"
    _schema_ready = False

    @classmethod
    def is_available(cls) -> bool:
        return bool(getattr(Config, "TIMELINE_DATABASE_URL", "")) and psycopg2 is not None

    @classmethod
    def initialize(cls) -> bool:
        """显式初始化 schema，可在应用启动时调用。"""
        return cls.ensure_schema()

    @classmethod
    def _connect(cls):
        if not cls.is_available():
            return None
        return psycopg2.connect(  # type: ignore[union-attr]
            Config.TIMELINE_DATABASE_URL,
            connect_timeout=5,
        )

    @classmethod
    def ensure_schema(cls) -> bool:
        if not cls.is_available():
            return False
        if cls._schema_ready:
            return True

        conn = None
        try:
            conn = cls._connect()
            if not conn:
                return False
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {cls.TABLE_NAME} (
                        event_id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL,
                        chapter_id TEXT NOT NULL,
                        chapter_number INTEGER NOT NULL,
                        chapter_title TEXT DEFAULT '',
                        event_index INTEGER NOT NULL,
                        event_data JSONB NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                cur.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_{cls.TABLE_NAME}_project_order
                    ON {cls.TABLE_NAME} (project_id, chapter_number, event_index, created_at, event_id)
                    """
                )
                cur.execute(
                    f"""
                    CREATE INDEX IF NOT EXISTS idx_{cls.TABLE_NAME}_project_chapter
                    ON {cls.TABLE_NAME} (project_id, chapter_id)
                    """
                )
            cls._schema_ready = True
            return True
        except Exception as exc:
            logger.warning(f"初始化长篇时间线数据库失败，已回退文件存储: {exc}")
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    @staticmethod
    def _strip_meta(event: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(event or {})
        for key in (
            "event_id",
            "project_id",
            "chapter_id",
            "chapter_number",
            "chapter_title",
            "event_index",
            "created_at",
            "updated_at",
            "source",
        ):
            payload.pop(key, None)
        return payload

    @staticmethod
    def _decode_event_data(raw: Any) -> Dict[str, Any]:
        if raw is None:
            return {}
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else {"event": raw}
            except Exception:
                return {"event": raw}
        return {}

    @classmethod
    def replace_chapter_events(cls, project_id: str, chapter_id: str, events: List[Dict[str, Any]]) -> bool:
        """替换某章节的时间线事件，适合章节重写/回滚后的幂等写入。"""
        if not cls.ensure_schema():
            return False

        conn = None
        try:
            conn = cls._connect()
            if not conn:
                return False
            conn.autocommit = False
            with conn.cursor() as cur:
                cur.execute(
                    f"DELETE FROM {cls.TABLE_NAME} WHERE project_id = %s AND chapter_id = %s",
                    (project_id, chapter_id),
                )
                for event in events or []:
                    if not isinstance(event, dict):
                        continue
                    event_id = str(event.get("event_id") or "").strip()
                    if not event_id:
                        continue
                    event_payload = cls._strip_meta(event)
                    cur.execute(
                        f"""
                        INSERT INTO {cls.TABLE_NAME} (
                            event_id,
                            project_id,
                            chapter_id,
                            chapter_number,
                            chapter_title,
                            event_index,
                            event_data,
                            created_at,
                            updated_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                        ON CONFLICT (event_id) DO UPDATE SET
                            project_id = EXCLUDED.project_id,
                            chapter_id = EXCLUDED.chapter_id,
                            chapter_number = EXCLUDED.chapter_number,
                            chapter_title = EXCLUDED.chapter_title,
                            event_index = EXCLUDED.event_index,
                            event_data = EXCLUDED.event_data,
                            updated_at = NOW()
                        """,
                        (
                            event_id,
                            project_id,
                            chapter_id,
                            int(event.get("chapter_number") or 0),
                            str(event.get("chapter_title") or ""),
                            int(event.get("event_index") or 0),
                            Json(event_payload) if Json is not None else json.dumps(event_payload, ensure_ascii=False),
                            event.get("created_at"),
                        ),
                    )
            conn.commit()
            return True
        except Exception as exc:
            if conn is not None and not conn.closed:
                conn.rollback()
            logger.warning(f"写入 PostgreSQL 时间线失败，回退文件存储: {exc}")
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    @classmethod
    def fetch_project_events(cls, project_id: str) -> Optional[List[Dict[str, Any]]]:
        """读取项目所有时间线事件。"""
        if not cls.ensure_schema():
            return None

        conn = None
        try:
            conn = cls._connect()
            if not conn:
                return None
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        event_id,
                        project_id,
                        chapter_id,
                        chapter_number,
                        chapter_title,
                        event_index,
                        event_data::text,
                        created_at::text,
                        updated_at::text
                    FROM {cls.TABLE_NAME}
                    WHERE project_id = %s
                    ORDER BY chapter_number ASC, event_index ASC, created_at ASC, event_id ASC
                    """,
                    (project_id,),
                )
                rows = cur.fetchall()
        except Exception as exc:
            logger.warning(f"读取 PostgreSQL 时间线失败，回退文件存储: {exc}")
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        events: List[Dict[str, Any]] = []
        for row in rows:
            event_data = cls._decode_event_data(row[6])
            events.append({
                "event_id": row[0],
                "project_id": row[1],
                "chapter_id": row[2],
                "chapter_number": row[3],
                "chapter_title": row[4],
                "event_index": row[5],
                "created_at": row[7],
                "updated_at": row[8],
                **event_data,
                "source": "postgres",
            })
        return events
