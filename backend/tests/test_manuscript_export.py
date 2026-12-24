"""Export reads the last published prose, independent of background work."""
import pytest
from flask import Flask

from app.api import novel_bp
from app.models import ChapterManager, NovelProjectManager


@pytest.mark.parametrize('fmt', ['txt', 'md'])
def test_export_includes_saved_prose_while_regenerating(tmp_path, monkeypatch, fmt):
    monkeypatch.setattr(NovelProjectManager, 'NOVEL_PROJECTS_DIR', str(tmp_path / 'projects'))
    monkeypatch.setattr(ChapterManager, 'CHAPTERS_DIR', str(tmp_path / 'chapters'))
    app = Flask(__name__)
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    pid = NovelProjectManager.create_project(name='雾港')['project_id']
    chapter = ChapterManager.create_chapter(pid, 1)
    chapter.update(title='风声', draft_text='上次保存的正文。', generation_task_id='replacement', status='generating')
    ChapterManager.save_chapter(chapter)
    empty = ChapterManager.create_chapter(pid, 2)
    empty.update(title='尚未落笔', generation_task_id='new', status='generating')
    ChapterManager.save_chapter(empty)
    response = app.test_client().get(f'/api/novel/project/{pid}/manuscript?format={fmt}')
    assert response.status_code == 200
    content = response.data.decode('utf-8-sig')
    assert content.count('上次保存的正文。') == 1
    assert '风声' in content and '尚未落笔' not in content
