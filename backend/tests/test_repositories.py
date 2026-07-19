import os
import tempfile


def _use_temp_storage(monkeypatch):
    from app.config import Config
    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager

    tmp = tempfile.TemporaryDirectory()
    upload_root = os.path.join(tmp.name, "uploads")
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", upload_root, raising=False)
    monkeypatch.setattr(Config, "NOVEL_PROJECTS_DIR", os.path.join(upload_root, "novel_projects"), raising=False)
    monkeypatch.setattr(Config, "NOVEL_CHAPTERS_DIR", os.path.join(upload_root, "novel_chapters"), raising=False)
    NovelProjectManager.NOVEL_PROJECTS_DIR = os.path.join(upload_root, "novel_projects")
    ChapterManager.CHAPTERS_DIR = os.path.join(upload_root, "novel_chapters")
    return tmp


def test_repositories_delegate_file_storage(monkeypatch):
    tmp = _use_temp_storage(monkeypatch)

    from app.repositories import ChapterRepository, CheckpointRepository, NovelProjectRepository, TimelineRepository
    from app.services.longform_timeline_store import LongformTimelineStore

    monkeypatch.setattr(LongformTimelineStore, "fetch_project_events", classmethod(lambda cls, project_id: None))
    monkeypatch.setattr(LongformTimelineStore, "replace_chapter_events", classmethod(lambda cls, project_id, chapter_id, events: False))

    projects = NovelProjectRepository()
    chapters = ChapterRepository()
    checkpoints = CheckpointRepository()
    timelines = TimelineRepository()

    project = projects.create(name="Repo Novel", genre="悬疑", core_hook="谜案", theme="选择")
    assert projects.get(project["project_id"])["name"] == "Repo Novel"

    project = projects.update_narrative_state(project["project_id"], {"timeline": []})
    chapter = chapters.create(project_id=project["project_id"], chapter_number=1)
    chapter["title"] = "第一章"
    chapter["timeline_events"] = [{"event": "线索出现"}]
    chapters.save(chapter)

    checkpoint = checkpoints.save_narrative_state_checkpoint(
        project_id=project["project_id"],
        chapter_id=chapter["chapter_id"],
        before_state=project.get("narrative_state") or {},
        update_state={"timeline": [{"event": "线索出现"}]},
        after_state={"timeline": [{"event": "线索出现"}]},
        merge_strategy="merge",
    )
    assert checkpoint["manifest"].startswith("manifest_")

    events = timelines.append_chapter_events(
        project_id=project["project_id"],
        chapter=chapter,
        timeline_events=chapter["timeline_events"],
    )
    assert events[0]["event"] == "线索出现"
    assert timelines.get_project_events(project["project_id"])

    tmp.cleanup()


def test_timeline_repository_double_writes_normalized_events(monkeypatch):
    tmp = _use_temp_storage(monkeypatch)

    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.repositories import TimelineRepository
    from app.services.longform_timeline_store import LongformTimelineStore

    postgres_calls = []

    def fake_replace(cls, project_id, chapter_id, events):
        postgres_calls.append({
            "project_id": project_id,
            "chapter_id": chapter_id,
            "events": list(events),
        })
        return True

    monkeypatch.setattr(LongformTimelineStore, "replace_chapter_events", classmethod(fake_replace))
    monkeypatch.setattr(LongformTimelineStore, "fetch_project_events", classmethod(lambda cls, project_id: None))

    project = NovelProjectManager.create_project(name="Timeline Repo", genre="悬疑")
    chapter = ChapterManager.create_chapter(project_id=project["project_id"], chapter_number=2)
    chapter.update({"title": "第二章"})

    events = TimelineRepository().append_chapter_events(
        project_id=project["project_id"],
        chapter=chapter,
        timeline_events=[
            "雨夜敲门",
            {"summary": "密信出现", "event_index": "7", "location": "书房"},
            123,
        ],
    )

    assert [event["event"] for event in events] == ["雨夜敲门", "密信出现"]
    assert events[0]["event_id"] == f"{chapter['chapter_id']}_001"
    assert events[0]["chapter_number"] == 2
    assert events[0]["chapter_title"] == "第二章"
    assert events[1]["event_index"] == 7
    assert postgres_calls == [{
        "project_id": project["project_id"],
        "chapter_id": chapter["chapter_id"],
        "events": events,
    }]

    file_events = TimelineRepository().get_project_events(project["project_id"])
    assert [event["event"] for event in file_events] == ["雨夜敲门", "密信出现"]

    tmp.cleanup()


def test_timeline_repository_reads_postgres_first(monkeypatch):
    tmp = _use_temp_storage(monkeypatch)

    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.repositories import TimelineRepository
    from app.services.longform_timeline_store import LongformTimelineStore

    monkeypatch.setattr(LongformTimelineStore, "replace_chapter_events", classmethod(lambda cls, project_id, chapter_id, events: False))

    project = NovelProjectManager.create_project(name="Timeline Repo", genre="悬疑")
    chapter = ChapterManager.create_chapter(project_id=project["project_id"], chapter_number=1)
    chapter.update({"title": "第一章"})
    TimelineRepository().append_chapter_events(
        project_id=project["project_id"],
        chapter=chapter,
        timeline_events=[{"event": "文件事件"}],
    )

    postgres_events = [{
        "event_id": "pg_001",
        "chapter_id": "pg_chapter",
        "chapter_number": 9,
        "chapter_title": "PG章",
        "event_index": 1,
        "event": "PG事件",
        "source": "postgres",
    }]
    monkeypatch.setattr(LongformTimelineStore, "fetch_project_events", classmethod(lambda cls, project_id: postgres_events))

    assert TimelineRepository().get_project_events(project["project_id"]) == postgres_events

    tmp.cleanup()


def test_timeline_repository_falls_back_to_file_when_postgres_empty(monkeypatch):
    tmp = _use_temp_storage(monkeypatch)

    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.repositories import TimelineRepository
    from app.services.longform_timeline_store import LongformTimelineStore

    monkeypatch.setattr(LongformTimelineStore, "replace_chapter_events", classmethod(lambda cls, project_id, chapter_id, events: True))
    monkeypatch.setattr(LongformTimelineStore, "fetch_project_events", classmethod(lambda cls, project_id: None))

    project = NovelProjectManager.create_project(name="Timeline Repo", genre="悬疑")
    chapter = ChapterManager.create_chapter(project_id=project["project_id"], chapter_number=1)
    chapter.update({"title": "第一章"})
    TimelineRepository().append_chapter_events(
        project_id=project["project_id"],
        chapter=chapter,
        timeline_events=[{"event": "文件兜底事件"}],
    )

    events = TimelineRepository().get_project_events(project["project_id"])
    assert len(events) == 1
    assert events[0]["event"] == "文件兜底事件"

    tmp.cleanup()


def test_character_review_history_diff_and_rollback(monkeypatch):
    tmp = _use_temp_storage(monkeypatch)

    from app.api.novel import utils as novel_utils
    from app.repositories import NovelProjectRepository

    projects = NovelProjectRepository()
    project = projects.create(name="Character Review", genre="玄幻")
    project_id = project["project_id"]

    before = [{"name": "甲", "public_goal": "查案", "secret": "无"}]
    after = [{"name": "甲", "public_goal": "查旧案", "secret": "藏着旧伤"}]
    projects.update_characters(project_id, before)

    manifest = novel_utils._save_character_review_checkpoint(
        project_id=project_id,
        before_characters=before,
        after_characters=after,
        reason="manual review",
    )
    projects.update_characters(project_id, after)

    reviews = novel_utils._list_character_review_summaries(project_id)
    assert reviews
    assert reviews[0]["review_id"] == manifest["review_id"]
    assert reviews[0]["diff_stats"]["additions"] > 0

    normalized_id, loaded, manifest_path = novel_utils._load_character_review_manifest(project_id, manifest["review_id"])
    assert normalized_id == manifest["review_id"]
    assert loaded["reason"] == "manual review"

    root = novel_utils._character_review_root(project_id)
    before_path = novel_utils._resolve_character_review_path(loaded["before"], root)
    before_payload = novel_utils._read_json_value(before_path)
    rollback_manifest = novel_utils._save_character_review_checkpoint(
        project_id=project_id,
        before_characters=projects.get(project_id)["characters"],
        after_characters=before_payload,
        reason="rollback",
        operation="rollback",
    )
    rolled_back = projects.update_characters(project_id, before_payload)

    assert rolled_back["characters"] == before
    assert rollback_manifest["operation"] == "rollback"
    assert len(novel_utils._list_character_review_summaries(project_id)) == 2

    tmp.cleanup()
