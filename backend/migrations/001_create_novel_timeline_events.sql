-- 长篇时间线数据库表
-- 与 backend/app/services/longform_timeline_store.py::LongformTimelineStore.ensure_schema 保持一致。

CREATE TABLE IF NOT EXISTS novel_timeline_events (
    event_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    chapter_number INTEGER NOT NULL,
    chapter_title TEXT DEFAULT '',
    event_index INTEGER NOT NULL,
    event_data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_novel_timeline_events_project_order
ON novel_timeline_events (project_id, chapter_number, event_index, created_at, event_id);

CREATE INDEX IF NOT EXISTS idx_novel_timeline_events_project_chapter
ON novel_timeline_events (project_id, chapter_id);
