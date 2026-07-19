import os
import tempfile


def test_timeline_database_fallback_and_append(monkeypatch):
    tmp = tempfile.TemporaryDirectory()
    from app.config import Config
    from app.models.novel_project import NovelProjectManager
    from app.models.chapter import ChapterManager

    upload_root = os.path.join(tmp.name, "uploads")
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", upload_root, raising=False)
    monkeypatch.setattr(Config, "NOVEL_PROJECTS_DIR", os.path.join(upload_root, "novel_projects"), raising=False)
    monkeypatch.setattr(Config, "NOVEL_CHAPTERS_DIR", os.path.join(upload_root, "novel_chapters"), raising=False)

    NovelProjectManager.NOVEL_PROJECTS_DIR = os.path.join(upload_root, "novel_projects")
    ChapterManager.CHAPTERS_DIR = os.path.join(upload_root, "novel_chapters")

    project = NovelProjectManager.create_project(name="Timeline Novel", genre="悬疑")
    chapter = ChapterManager.create_chapter(project_id=project["project_id"], chapter_number=1)
    chapter.update({
        "title": "第一章",
        "timeline_events": [
            {"event": "甲到达旧仓库", "location": "旧仓库", "characters": ["甲"], "cause_and_effect": "追查线索"}
        ],
    })

    events = NovelProjectManager.append_timeline_database(
        project_id=project["project_id"],
        chapter=chapter,
        timeline_events=chapter["timeline_events"],
    )
    assert events[0]["event"] == "甲到达旧仓库"

    stored = NovelProjectManager.get_timeline_database(project["project_id"])
    assert stored
    assert stored[0]["event"] == "甲到达旧仓库"

    tmp.cleanup()
