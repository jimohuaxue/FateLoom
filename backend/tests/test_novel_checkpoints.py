import json
import os
import tempfile

import pytest


@pytest.fixture()
def app_client(monkeypatch):
    tmp = tempfile.TemporaryDirectory()

    # Patch storage roots before importing app modules that bind class constants.
    from app.config import Config

    upload_root = os.path.join(tmp.name, "uploads")
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", upload_root, raising=False)
    monkeypatch.setattr(Config, "NOVEL_CHAPTERS_DIR", os.path.join(upload_root, "novel_chapters"), raising=False)
    monkeypatch.setattr(Config, "NOVEL_PROJECTS_DIR", os.path.join(upload_root, "novel_projects"), raising=False)
    monkeypatch.setattr(Config, "DEBUG", False, raising=False)
    monkeypatch.setattr(Config, "SECRET_KEY", "test-secret", raising=False)
    monkeypatch.setattr(Config, "CORS_ORIGINS", ["http://localhost:3000"], raising=False)

    from app.models.novel_project import NovelProjectManager
    from app.models.chapter import ChapterManager
    from app.models.task import TaskManager

    NovelProjectManager.NOVEL_PROJECTS_DIR = os.path.join(upload_root, "novel_projects")
    ChapterManager.CHAPTERS_DIR = os.path.join(upload_root, "novel_chapters")
    TaskManager.TASKS_DIR = os.path.join(upload_root, "task_states")
    TaskManager._instance = None

    # Avoid importing simulation blueprints and runner dependencies in this focused API suite.
    from flask import Flask, request
    from flask_cors import CORS
    from app.api import novel_bp

    def create_test_app(config_class=Config):
        app = Flask(__name__)
        app.config.from_object(config_class)
        app.json.ensure_ascii = False
        CORS(app, resources={r"/api/*": {"origins": "*"}})

        @app.before_request
        def set_default_locale():
            from app.utils.locale import set_locale
            set_locale(request.headers.get('Accept-Language', 'zh'))

        app.register_blueprint(novel_bp, url_prefix='/api/novel')
        return app

    create_app = create_test_app

    app = create_app(Config)
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client
    tmp.cleanup()


@pytest.fixture()
def sample_project(app_client):
    from app.models.novel_project import NovelProjectManager
    from app.models.chapter import ChapterManager

    project = NovelProjectManager.create_project(name="Test Novel", genre="玄幻")
    project_id = project["project_id"]
    chapter = ChapterManager.create_chapter(project_id=project_id, chapter_number=1)
    chapter.update(
        {
            "title": "第一章",
            "summary": "开端",
            "draft_text": "正文" * 200,
            "word_count": 300,
            "narrative_state_update": {
                "character_states": [{"name": "甲", "current_goal": "出发"}],
                "relationships": {},
                "foreshadowing": [{"id": "clue_1", "content": "玉佩", "status": "planted"}],
                "timeline": [{"event": "甲出发"}],
                "reader_known_facts": ["甲有玉佩"],
                "world_state": {},
            },
        }
    )
    ChapterManager.save_chapter(chapter)

    before = project["narrative_state"]
    after = {
        "character_states": [{"name": "甲", "current_goal": "出发"}],
        "relationships": {},
        "foreshadowing": [{"id": "clue_1", "content": "玉佩", "status": "planted"}],
        "timeline": [{"event": "甲出发"}],
        "reader_known_facts": ["甲有玉佩"],
        "world_state": {"weather": "snow"},
    }
    checkpoint = NovelProjectManager.save_narrative_state_checkpoint(
        project_id=project_id,
        chapter_id=chapter["chapter_id"],
        before_state=before,
        update_state=chapter["narrative_state_update"],
        after_state=after,
        merge_strategy="merge",
    )
    NovelProjectManager.update_narrative_state(project_id, after)
    chapter["narrative_state_confirmed"] = True
    chapter["confirmed_narrative_state"] = after
    chapter["narrative_state_checkpoint"] = checkpoint
    ChapterManager.save_chapter(chapter)
    project = NovelProjectManager.get_project(project_id)
    project["chapters"] = [chapter["chapter_id"]]
    NovelProjectManager.save_project(project)
    return {"project": project, "chapter": chapter, "checkpoint": checkpoint}


def test_project_checkpoint_overview_and_diff(sample_project, app_client):
    project_id = sample_project["project"]["project_id"]
    checkpoint_id = os.path.splitext(os.path.basename(sample_project["checkpoint"]["manifest"]))[0]

    overview = app_client.get(f"/api/novel/project/{project_id}/checkpoints")
    assert overview.status_code == 200
    body = overview.get_json()
    assert body["success"] is True
    assert body["data"]["checkpoints_count"] == 1
    assert body["data"]["checkpoints"][0]["checkpoint_id"] == checkpoint_id

    diff = app_client.get(f"/api/novel/project/{project_id}/checkpoint/{checkpoint_id}/diff")
    assert diff.status_code == 200
    diff_body = diff.get_json()
    assert diff_body["success"] is True
    assert "world_state" in diff_body["data"]["diff"]
    assert diff_body["data"]["diff_stats"]["additions"] > 0


def test_compare_current_with_history_and_rollback(sample_project, app_client):
    from app.models.novel_project import NovelProjectManager

    project_id = sample_project["project"]["project_id"]
    checkpoint_id = os.path.splitext(os.path.basename(sample_project["checkpoint"]["manifest"]))[0]

    compare = app_client.post(
        f"/api/novel/project/{project_id}/checkpoint/compare",
        json={"left_version": "current", "right_checkpoint": checkpoint_id, "right_version": "before"},
    )
    assert compare.status_code == 200
    compare_body = compare.get_json()
    assert compare_body["success"] is True
    assert compare_body["data"]["right"]["summary"]["timeline"] == 0
    assert compare_body["data"]["diff_stats"]["deletions"] > 0

    rollback = app_client.post(
        f"/api/novel/project/{project_id}/checkpoint/{checkpoint_id}/rollback",
        json={"target_version": "before", "reason": "unit test"},
    )
    assert rollback.status_code == 200
    rollback_body = rollback.get_json()
    assert rollback_body["success"] is True
    assert rollback_body["data"]["status"] == "rolled_back"

    project = NovelProjectManager.get_project(project_id)
    assert project["narrative_state"]["timeline"] == []

    overview = app_client.get(f"/api/novel/project/{project_id}/checkpoints").get_json()
    assert overview["data"]["checkpoints_count"] == 2
    assert overview["data"]["rollback_count"] == 1


def test_batch_consistency_check_reports_pending_writeback(sample_project, app_client):
    from app.models.chapter import ChapterManager

    project_id = sample_project["project"]["project_id"]
    chapter2 = ChapterManager.create_chapter(project_id=project_id, chapter_number=2)
    chapter2.update(
        {
            "title": "第二章",
            "summary": "推进",
            "draft_text": "新的正文" * 120,
            "word_count": 300,
            "narrative_state_update": {"timeline": [{"event": "继续前行"}]},
        }
    )
    ChapterManager.save_chapter(chapter2)

    res = app_client.post(f"/api/novel/project/{project_id}/chapters/consistency-check")
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["summary"]["total_chapters"] == 2
    assert body["data"]["summary"]["pending_writebacks"] == 1
    assert any(issue["code"] == "pending_writeback" for issue in body["data"]["issues"])


def test_chapter_version_snapshot_diff_and_restore(sample_project, app_client):
    chapter_id = sample_project["chapter"]["chapter_id"]

    update = app_client.put(
        f"/api/novel/chapter/{chapter_id}",
        json={
            "title": "第一章：改",
            "summary": "开端改写",
            "draft_text": "新版正文\n第二行",
        },
    )
    assert update.status_code == 200
    update_body = update.get_json()
    assert update_body["success"] is True
    assert update_body["data"]["title"] == "第一章：改"

    versions = app_client.get(f"/api/novel/chapter/{chapter_id}/versions")
    assert versions.status_code == 200
    versions_body = versions.get_json()
    assert versions_body["success"] is True
    assert versions_body["data"]["count"] == 1
    version = versions_body["data"]["versions"][0]
    assert version["title"] == "第一章"
    assert version["draft_preview"].startswith("正文")

    diff = app_client.get(f"/api/novel/chapter/{chapter_id}/version/{version['version_id']}/diff")
    assert diff.status_code == 200
    diff_body = diff.get_json()
    assert diff_body["success"] is True
    assert "--- " in diff_body["data"]["diff"]
    assert "+新版正文" in diff_body["data"]["diff"]

    restore = app_client.post(f"/api/novel/chapter/{chapter_id}/version/{version['version_id']}/restore")
    assert restore.status_code == 200
    restore_body = restore.get_json()
    assert restore_body["success"] is True
    assert restore_body["data"]["title"] == "第一章"
    assert restore_body["data"]["draft_text"].startswith("正文")

    versions_after_restore = app_client.get(f"/api/novel/chapter/{chapter_id}/versions").get_json()
    assert versions_after_restore["data"]["count"] == 2


def test_delete_chapter_blocks_active_generation_task(sample_project, app_client):
    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.models.task import TaskManager, TaskStatus

    project = NovelProjectManager.get_project(sample_project["project"]["project_id"])
    chapter = ChapterManager.create_chapter(project_id=project["project_id"], chapter_number=2)
    task_manager = TaskManager()
    task_id = task_manager.create_task("chapter_generation", metadata={"chapter_id": chapter["chapter_id"]})
    task_manager.update_task(task_id, status=TaskStatus.PROCESSING)
    task_manager.mark_task_active(task_id)
    chapter["generation_task_id"] = task_id
    ChapterManager.save_chapter(chapter)
    project["chapters"] = list(project.get("chapters") or []) + [chapter["chapter_id"]]
    NovelProjectManager.save_project(project)

    res = app_client.delete(f"/api/novel/chapter/{chapter['chapter_id']}")

    assert res.status_code == 409
    body = res.get_json()
    assert body["success"] is False
    assert body["data"]["task_id"] == task_id
    assert ChapterManager.get_chapter(chapter["chapter_id"]) is not None

    task_manager.mark_task_inactive(task_id)


def test_delete_chapter_allows_interrupted_generation_lock(sample_project, app_client):
    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.models.task import TaskManager, TaskStatus

    project = NovelProjectManager.get_project(sample_project["project"]["project_id"])
    chapter = ChapterManager.create_chapter(project_id=project["project_id"], chapter_number=2)
    task_manager = TaskManager()
    task_id = task_manager.create_task("chapter_generation", metadata={"chapter_id": chapter["chapter_id"]})
    task_manager.update_task(task_id, status=TaskStatus.PROCESSING)
    chapter["generation_task_id"] = task_id
    chapter["status"] = "planning"
    ChapterManager.save_chapter(chapter)
    project["chapters"] = list(project.get("chapters") or []) + [chapter["chapter_id"]]
    NovelProjectManager.save_project(project)

    res = app_client.delete(f"/api/novel/chapter/{chapter['chapter_id']}")

    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["deleted"] is True
    assert ChapterManager.get_chapter(chapter["chapter_id"]) is None
    assert chapter["chapter_id"] not in NovelProjectManager.get_project(project["project_id"])["chapters"]


def test_delete_chapter_removes_files_and_project_index(sample_project, app_client):
    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager

    project_id = sample_project["project"]["project_id"]
    chapter_id = sample_project["chapter"]["chapter_id"]
    assert ChapterManager.get_chapter(chapter_id) is not None
    assert chapter_id in NovelProjectManager.get_project(project_id)["chapters"]

    res = app_client.delete(f"/api/novel/chapter/{chapter_id}")
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["deleted"] is True

    assert ChapterManager.get_chapter(chapter_id) is None
    assert chapter_id not in NovelProjectManager.get_project(project_id)["chapters"]

    missing = app_client.delete(f"/api/novel/chapter/{chapter_id}")
    assert missing.status_code == 404


def test_generate_chapter_auto_advances_existing_chapter_number(sample_project, app_client, monkeypatch):
    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.models.task import TaskManager
    import app.api.novel as novel_api
    import app.services.chapter_agent as chapter_agent_module

    project_id = sample_project["project"]["project_id"]
    project = NovelProjectManager.get_project(project_id)
    project["narrative_config"] = {"pacing": {"target_word_count": 3000}}
    project["chapter_plan"] = {"chapter_goals": ["承接第一章继续推进"]}
    project["status"] = "ready"
    NovelProjectManager.save_project(project)

    class ImmediateThread:
        def __init__(self, target, daemon=None):
            self.target = target
            self.daemon = daemon

        def start(self):
            self.target()

    class FakeChiefEditorAgent:
        def __init__(self, graph_id, project_id, chapter_request=None):
            self.chapter_request = chapter_request or {}

        def generate_chapter(self, chapter_id, progress_callback=None):
            chapter = ChapterManager.get_chapter(chapter_id)
            assert chapter["chapter_number"] == 2
            assert chapter["chapter_request"]["chapter_number"] == 2
            assert chapter["chapter_request"]["chapter_goal"] == ["用户误传第一章"]
            if progress_callback:
                progress_callback("finalizing", 100, "ok")
            chapter.update(
                    {
                        "title": "第二章",
                        "summary": "承接第一章继续推进",
                        "planning": {"scenes": []},
                        "scenes": [],
                        "draft_text": "第二章正文",
                        "narrative_state_update": {"timeline": [{"event": "第二章事件"}]},
                    }
            )
            return chapter

    def fake_create_task(self, task_type, metadata=None):
        return "task_fake"

    def fake_update_task(self, *args, **kwargs):
        return None

    def fake_complete_task(self, task_id, result=None):
        return None

    monkeypatch.setattr(novel_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(TaskManager, "create_task", fake_create_task)
    monkeypatch.setattr(TaskManager, "update_task", fake_update_task)
    monkeypatch.setattr(TaskManager, "complete_task", fake_complete_task)
    monkeypatch.setattr(chapter_agent_module, "ChiefEditorAgent", FakeChiefEditorAgent)

    res = app_client.post(
        "/api/novel/chapter/generate",
        json={
            "project_id": project_id,
            "chapter_number": 1,
            "chapter_request": {
                "chapter_number": 1,
                "chapter_goal": ["用户误传第一章"],
            },
        },
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["chapter_number"] == 2

    created = ChapterManager.get_chapter(body["data"]["chapter_id"])
    assert created["chapter_number"] == 2
    assert created["chapter_request"]["chapter_number"] == 2
    assert created["title"] == "第二章"


def test_chief_editor_builds_story_progression_context(sample_project):
    from app.models.chapter import ChapterManager
    from app.models.novel_project import NovelProjectManager
    from app.services import chapter_agent

    class DummyLLM:
        def __init__(self, *args, **kwargs):
            pass

    class DummyZepTools:
        def quick_search(self, *args, **kwargs):
            return None

    project_id = sample_project["project"]["project_id"]
    project = NovelProjectManager.get_project(project_id)
    project["narrative_config"] = {"pacing": {"overall_pace": "中"}}
    project["chapter_plan"] = {"chapter_goals": ["继续推进"]}
    NovelProjectManager.save_project(project)

    first = ChapterManager.get_chapter(sample_project["chapter"]["chapter_id"])
    first["next_chapter_hook"] = "门外传来第二个脚步声"
    first["summary"] = "第一章完成出发，并留下脚步声悬念"
    ChapterManager.save_chapter(first)

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(chapter_agent, "LLMClient", DummyLLM)
        monkeypatch.setattr(chapter_agent, "ZepToolsService", lambda: DummyZepTools())
        agent = chapter_agent.ChiefEditorAgent(
            graph_id="graph_test",
            project_id=project_id,
            chapter_request={"chapter_number": 2},
        )
        assert agent.story_progression["previous_chapter_count"] == 1
        assert agent.story_progression["last_chapter"]["chapter_number"] == 1
        assert "脚步声" in agent._story_progression_text()
        assert "不得重写第一章" in agent._continuation_rules(2)
    finally:
        monkeypatch.undo()


def test_author_preferences_timeline_and_next_recommendation(sample_project, app_client):
    from app.models.chapter import ChapterManager, ChapterStatus
    from app.models.novel_project import NovelProjectManager

    project_id = sample_project["project"]["project_id"]

    pref_update = app_client.put(
        f"/api/novel/project/{project_id}/author-preferences",
        json={
            "style_likes": ["短句推进", "对白带潜台词"],
            "style_dislikes": ["空泛抒情"],
            "plot_preferences": ["每章至少一个选择压力"],
            "character_preferences": [],
            "revision_notes": ["保留章末钩子"],
        },
    )
    assert pref_update.status_code == 200
    pref_body = pref_update.get_json()
    assert pref_body["success"] is True
    assert "短句推进" in pref_body["data"]["style_likes"]

    chapter2 = ChapterManager.create_chapter(project_id=project_id, chapter_number=2)
    chapter2.update(
        {
            "status": ChapterStatus.COMPLETED.value,
            "title": "第二章",
            "summary": "主角沿上一章线索继续推进",
            "draft_text": "第二章正文",
            "next_chapter_hook": "黑衣人递来一封没有署名的旧信",
            "narrative_state_update": {
                "character_states": [{"name": "甲", "current_goal": "追查旧信"}],
                "relationships": {},
                "foreshadowing": [{"id": "clue_letter", "content": "旧信", "status": "planted"}],
                "timeline": [{
                    "date": "第二日",
                    "location": "渡口",
                    "event": "甲收到旧信",
                    "characters": ["甲", "黑衣人"],
                    "cause_and_effect": "旧信把第一章线索引向渡口",
                }],
                "reader_known_facts": ["旧信存在"],
                "world_state": {},
            },
        }
    )
    ChapterManager.save_chapter(chapter2)

    confirm = app_client.post(f"/api/novel/chapter/{chapter2['chapter_id']}/confirm-state", json={})
    assert confirm.status_code == 200
    assert confirm.get_json()["success"] is True

    timeline = app_client.get(f"/api/novel/project/{project_id}/timeline")
    assert timeline.status_code == 200
    timeline_body = timeline.get_json()
    assert timeline_body["success"] is True
    assert any(event["chapter_id"] == chapter2["chapter_id"] and event["event"] == "甲收到旧信" for event in timeline_body["data"]["events"])

    recommendation = app_client.get(f"/api/novel/project/{project_id}/next-chapter-recommendation")
    assert recommendation.status_code == 200
    rec_body = recommendation.get_json()
    assert rec_body["success"] is True
    assert rec_body["data"]["chapter_number"] == 3
    assert rec_body["data"]["based_on_chapter"] == chapter2["chapter_id"]
    assert "旧信" in "\n".join(rec_body["data"]["required_events"])


def test_structured_markdown_contains_level3_agent_blocks(sample_project):
    from app.models.chapter import ChapterManager

    chapter = sample_project["chapter"]
    chapter.update(
        {
            "style_polish": {
                "risk_level": "低",
                "style_notes": ["统一对白节奏"],
                "changed_summary": "保留剧情，只调整句式。",
            },
            "character_arc_check": {
                "risk_level": "低",
                "passed": True,
                "arc_changes": [{"character": "甲", "from_stage": "犹豫", "to_stage": "行动", "evidence": "甲主动出发"}],
            },
            "reader_experience_check": {
                "hook_score": 8,
                "tension_score": 7,
                "clarity_score": 9,
                "reader_questions": ["玉佩从何而来？"],
            },
            "author_preference_learning": {
                "confidence": 0.8,
                "evidence": ["作者保留章末钩子"],
                "summary": "偏好强钩子收束",
            },
        }
    )
    markdown = ChapterManager.format_chapter_markdown(chapter)
    assert "## 文风润色 Agent" in markdown
    assert "## 人物弧光 Agent" in markdown
    assert "## 读者体验 Agent" in markdown
    assert "## 作者偏好学习" in markdown
    assert "统一对白节奏" in markdown


def test_next_chapter_recommendation_uses_llm_when_available(sample_project, app_client, monkeypatch):
    import app.api.novel as novel_api

    class FakeLLM:
        def __init__(self, *args, **kwargs):
            pass

        def chat_json(self, *args, **kwargs):
            return {
                "title_hint": "暴风雨前夜",
                "chapter_goal": ["让主角主动做出选择"],
                "required_events": ["旧信必须被拆开"],
                "appearing_characters": ["甲", "黑衣人"],
                "location": "渡口",
                "emotional_target": "悬疑上扬",
                "conflict_type": "秘密揭示",
                "ending_hook": "门外响起第三次敲门声",
                "reason": "从压抑到爆发的创造性推进",
                "creative_angle": "用一次意外访客打断追查",
            }

    monkeypatch.setattr(novel_api, "LLMClient", FakeLLM)

    project_id = sample_project["project"]["project_id"]
    res = app_client.get(f"/api/novel/project/{project_id}/next-chapter-recommendation")
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["recommendation_source"] == "llm"
    assert body["data"]["title_hint"] == "暴风雨前夜"
    assert "旧信必须被拆开" in body["data"]["required_events"]
    assert body["data"]["creative_angle"] == "用一次意外访客打断追查"


def test_schema_validation_rejects_invalid_novel_payloads(app_client):
    bad_project = app_client.post('/api/novel/project', json={'characters': 'not-a-list'})
    assert bad_project.status_code == 400
    bad_project_body = bad_project.get_json()
    assert bad_project_body['success'] is False
    assert bad_project_body['error'] == '请求参数校验失败'

    bad_chapter = app_client.post('/api/novel/chapter/generate', json={'chapter_number': 1})
    assert bad_chapter.status_code == 400
    bad_chapter_body = bad_chapter.get_json()
    assert bad_chapter_body['success'] is False
    assert bad_chapter_body['error'] == '请求参数校验失败'

    bad_compare = app_client.post(
        '/api/novel/project/proj_missing/checkpoint/compare',
        json={'left_version': 'invalid'},
    )
    # Project existence is checked before payload parsing on this endpoint.
    assert bad_compare.status_code in {400, 404}
