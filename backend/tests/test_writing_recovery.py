"""Writing recovery: use real files, public routes and no external model calls."""
from pathlib import Path

import pytest
from flask import Flask

from app.api import novel_bp
from app.models import ChapterManager as C, NovelProjectManager as P, TaskManager, TaskStatus


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(tmp_path / 'projects'))
    monkeypatch.setattr(C, 'CHAPTERS_DIR', str(tmp_path / 'chapters'))
    monkeypatch.setattr(TaskManager, 'TASKS_DIR', str(tmp_path / 'tasks'))
    monkeypatch.setattr(TaskManager, '_instance', None)
    app = Flask(__name__)
    app.config.update(TESTING=True)
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    return app.test_client()


@pytest.mark.parametrize('field,kind,stage', [
    ('graph_build_task_id', 'novel_graph_build', 'graph'),
    ('character_generation_task_id', 'character_generation', 'characters'),
    ('narrative_config_task_id', 'narrative_config_generation', 'config'),
])
@pytest.mark.parametrize('state', ['processing', 'pending', 'failed', 'missing'])
def test_reopen_interrupted_project(client, field, kind, stage, state):
    project = P.create_project(name='灯塔')
    pid = project['project_id']
    project['characters'] = [{'name': '林光'}]
    manager = TaskManager()
    tid = manager.create_task(kind, {'project_id': pid})
    if state == 'missing':
        Path(manager._task_path(tid)).unlink()
    else:
        manager.update_task(tid, status=TaskStatus(state), progress=50,
                            message='尚未结束', error='上游中断' if state == 'failed' else None)
    project[field] = tid
    P.save_project(project)
    TaskManager._instance = None  # the worker cannot survive this restart
    url = f'/api/novel/project/{pid}'
    body = client.get(url).get_json()['data']
    assert body[field] is None
    assert body['task_failure']['stage'] == stage
    assert body['task_failure']['reason'] == {'missing': 'missing', 'failed': 'failed'}.get(state, 'interrupted')
    assert body['characters'] == project['characters']
    assert body['updated_at'] == project['updated_at']
    assert P.get_project(pid)[field] is None
    assert client.get(url).get_json()['data'] == body
    if state != 'missing':
        assert TaskManager().get_task(tid).status == TaskStatus.FAILED


@pytest.mark.parametrize('field,endpoint', [
    ('graph_build_task_id', 'build-graph'),
    ('character_generation_task_id', 'characters/generate'),
    ('narrative_config_task_id', 'narrative-config/generate'),
])
def test_preparation_is_single_flight_and_closes_failed_tasks(client, monkeypatch, field, endpoint):
    from types import SimpleNamespace
    from app.api import novel
    from app.utils.llm_client import LLMClient
    pending = []
    def defer(*, target, daemon):
        return SimpleNamespace(start=lambda: pending.append(target))
    monkeypatch.setattr(novel, 'threading', SimpleNamespace(Thread=defer))
    def offline(*args, **kwargs):
        raise RuntimeError('No model available')
    monkeypatch.setattr(LLMClient, '__init__', offline)
    p = P.create_project(name='风灯')
    pid = p['project_id']
    P.save_extracted_text(pid, '港口有一盏灯。')
    p.update(graph_id='local_test', characters=[{'name': '林光'}])
    P.save_project(p)
    url = f'/api/novel/project/{pid}/{endpoint}'
    start = client.post(url, json={})
    assert start.status_code == 200
    tid = start.get_json()['data']['task_id']
    assert P.get_project(pid)[field] == tid
    again = client.post(url, json={})
    assert again.get_json()['data']['task_id'] == tid and len(pending) == 1
    fresh = client.get(f'/api/novel/project/{pid}').get_json()['data']
    assert fresh[field] == tid
    fresh['theme'] = '作者刚刚修改的主题'
    P.save_project(fresh)
    pending[0]()
    failed = P.get_project(pid)
    assert failed[field] is None
    assert failed['task_failure']['reason'] == 'failed'
    assert failed['theme'] == '作者刚刚修改的主题'
    assert TaskManager().get_task(tid).status == TaskStatus.FAILED
    retry = client.post(url, json={}).get_json()['data']
    assert retry['task_id'] != tid and len(pending) == 2
    assert not P.get_project(pid).get('task_failure')


@pytest.mark.parametrize('field,endpoint,result', [
    ('graph_build_task_id', 'build-graph', {'node_count': 1}),
    ('character_generation_task_id', 'characters/generate', [{'name': '旧结果'}]),
    ('narrative_config_task_id', 'narrative-config/generate', {'narrative_config': {'style': '旧结果'}}),
])
@pytest.mark.parametrize('change', ['deleted', 'replaced', 'unchanged'])
def test_preparation_succeeds_only_if_result_is_saved(client, monkeypatch, field, endpoint, result, change):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.api import novel
    from app.services import narrative_config_generator, novel_character_generator, zep_entity_reader

    p = P.create_project(name='灯塔')
    pid = p['project_id']
    p.update(graph_id='local_test', characters=[{'name': '林光'}])
    P.save_project(p)
    P.save_extracted_text(pid, '港口有一盏灯。')
    manager = TaskManager()
    snapshots = []

    def return_late_result(*args, **kwargs):
        # Change ownership after the worker reads its inputs but before it publishes.
        if change == 'deleted':
            P.delete_project(pid)
        elif change == 'replaced':
            current = P.get_project(pid)
            old = manager.get_task(current[field])
            current[field] = manager.create_task(old.task_type, old.metadata)
            current['theme'] = '作者的新主题'
            P.save_project(current)
        snapshots.append(P.get_project(pid))
        return result

    monkeypatch.setattr(novel, 'threading', SimpleNamespace(
        Thread=lambda **kwargs: SimpleNamespace(start=kwargs['target'])))
    ontology = Mock()
    ontology.generate_novel.return_value = {}
    builder = Mock()
    builder.create_graph.return_value = 'old_graph'
    builder.get_graph_data.side_effect = return_late_result
    monkeypatch.setattr(novel.projects, 'OntologyGenerator', lambda: ontology)
    monkeypatch.setattr(novel.projects, 'GraphBuilderService', lambda: builder)
    reader = Mock()
    reader.filter_defined_entities.return_value.entities = []
    monkeypatch.setattr(zep_entity_reader, 'ZepEntityReader', lambda: reader)
    monkeypatch.setattr(novel_character_generator, 'NovelCharacterGenerator',
                        lambda **kw: SimpleNamespace(generate_from_entities=return_late_result))
    monkeypatch.setattr(narrative_config_generator, 'NarrativeConfigGenerator',
                        lambda **kw: SimpleNamespace(generate_config=return_late_result))

    response = client.post(f'/api/novel/project/{pid}/{endpoint}', json={})
    assert response.status_code == 200
    assert len(snapshots) == 1
    task = manager.get_task(response.get_json()['data']['task_id'])
    if change == 'unchanged':
        assert task.status == TaskStatus.COMPLETED and task.result
        assert P.get_project(pid)[field] is None
        return
    assert task.status == TaskStatus.FAILED
    assert task.error and task.result is None
    assert P.get_project(pid) == snapshots[0]
    if change == 'replaced':
        assert manager.get_task(snapshots[0][field]).status == TaskStatus.PENDING
    else:
        assert snapshots[0] is None


def test_old_worker_cannot_replace_newer_work(client):
    from app.api.novel.recovery import finish_stage
    p = P.create_project()
    p['graph_build_task_id'] = 'current'
    P.save_project(p)
    assert not finish_stage(p['project_id'], 'graph', 'previous', {'graph_id': 'discard'})
    assert P.get_project(p['project_id'])['graph_build_task_id'] == 'current'
    assert finish_stage(p['project_id'], 'graph', 'current', {'graph_id': 'correct'})
    assert P.get_project(p['project_id'])['graph_id'] == 'correct'


def test_autosave_is_separate_survives_reload_and_detects_conflicts(client):
    pid = P.create_project()['project_id']
    c = C.create_chapter(pid, 1)
    c.update(title='初稿', draft_text='旧版本', word_count=3)
    C.save_chapter(c)
    base = '/api/novel/chapter/' + c['chapter_id']
    version = c['updated_at']
    draft = {'title':'潮汐', 'summary':'回港', 'draft_text':'最后一盏灯。', 'base_updated_at':version}
    put = client.put(base+'/draft', json=draft)
    assert put.status_code == 200
    stamp = put.get_json()['data']['saved_at']
    assert client.get(base).get_json()['data']['draft_text'] == '旧版本'
    assert not C.list_chapter_versions(c['chapter_id'])
    assert client.get(base+'/draft').get_json()['data']['draft_text'] == '最后一盏灯。'
    # A late write from an older window must not replace a newer recovery copy.
    assert client.put(base+'/draft', json=dict(draft, title='落后窗口')).status_code == 409
    assert client.delete(base+'/draft',json={'saved_at':'outdated'}).status_code == 409
    draft['saved_at'] = stamp
    draft['draft_text'] = '最后一盏灯。归航。'
    saved = client.put(base+'/draft', json=draft).get_json()['data']
    result = client.put(base, json={**draft,'draft_saved_at':saved['saved_at']})
    assert result.status_code == 200
    final = result.get_json()['data']
    assert final['word_count'] == len(draft['draft_text'])
    assert len(C.list_chapter_versions(c['chapter_id'])) == 1
    assert client.get(base+'/draft').get_json()['data'] is None
    assert client.put(base, json=draft).status_code == 409
    assert client.put(base+'/draft', json=draft).status_code == 409
    assert client.put(base+'/draft', json={**draft, 'base_updated_at': final['updated_at'], 'saved_at':None}).status_code == 200
    newer = client.get(base+'/draft').get_json()['data']
    assert client.delete(base+'/draft',json={'saved_at':newer['saved_at']}).status_code == 200
    assert client.get(base+'/draft').get_json()['data'] is None
    assert client.get(base).get_json()['data']['draft_text'] == draft['draft_text']


def test_chapter_reopens_after_restart_without_erasing_text(client):
    pid = P.create_project()['project_id']
    ch = C.create_chapter(pid, 2)
    manager = TaskManager()
    task = manager.create_task('chapter_generation', {'chapter_id': ch['chapter_id']})
    manager.update_task(task, status=TaskStatus.PROCESSING)
    manager.mark_task_active(task)
    ch.update(generation_task_id=task,status='generating',draft_text='未完成的稿子')
    C.save_chapter(ch)
    url = '/api/novel/chapter/' + ch['chapter_id']
    assert client.put(url,json={'draft_text':'冲突'}).status_code == 409
    assert client.get(url).get_json()['data']['generation_task_id'] == task
    TaskManager._instance = None
    chapters = client.get(f'/api/novel/project/{pid}/chapters').get_json()['data']
    assert chapters[0]['status'] == 'failed' and not chapters[0]['generation_task_id']
    assert client.get(url).get_json()['data']['draft_text'] == '未完成的稿子'
    assert client.post(url+'/regenerate',json={}).status_code == 400  # no longer locked, missing config


def test_library_search_reaches_older_titles_and_orders_by_edit(client):
    first = P.create_project(name='旧港的灯塔', genre='悬疑')
    P.create_project(name='春日')
    P.create_project(name='星海',core_hook='失踪的灯塔')
    first['theme'] = '重逢'
    P.save_project(first)
    url = '/api/novel/project/list'
    page = client.get(url,query_string={'q':'灯塔','limit':1}).get_json()
    assert page['total'] == 2 and page['has_more']
    assert page['data'][0]['name'] == first['name']
    page2 = client.get(url,query_string={'q':'灯塔','limit':1,'offset':1}).get_json()
    assert not page2['has_more'] and page2['data'][0]['name']=='星海'
    # One damaged book should not hide the rest of the library.
    broken = Path(P.NOVEL_PROJECTS_DIR) / 'novel_damaged'
    broken.mkdir()
    (broken / 'novel_project.json').write_text('{', encoding='utf-8')
    result = client.get(url).get_json()
    assert result['count'] == 3 and result['unreadable'] == 1


def test_export_is_ordered_and_never_includes_recovery_copies_or_agent_notes(client):
    p = P.create_project(name='纸灯')
    pid = p['project_id']
    a = C.create_chapter(pid, 2)
    b = C.create_chapter(pid, 1)
    a.update(draft_text='第二段。',title='回信',summary='不要导出的提示词')
    b.update(draft_text='第一段。',title='去信')
    C.save_chapter(a)
    C.save_chapter(b)
    client.put('/api/novel/chapter/'+a['chapter_id']+'/draft',json={
        'title':'另稿','summary':'','draft_text':'只应暂存','base_updated_at':a['updated_at']})
    url = f'/api/novel/project/{pid}/manuscript'
    for fmt in ('txt', 'md'):
        result = client.get(url,query_string={'format':fmt})
        assert result.status_code == 200
        novel = result.data.decode('utf-8-sig')
        assert novel.index('第一段。') < novel.index('第二段。')
        assert '纸灯' in novel and '去信' in novel and '不要导出' not in novel and '只应暂存' not in novel
        assert 'attachment' in result.headers['Content-Disposition']
    assert client.get(url+'?format=pdf').status_code==400
    assert client.get('/api/novel/project/bad/manuscript').status_code==404


def test_library_tiles_match_real_chapters_and_latest_saved_text(client):
    first = P.create_project(name='风暴灯')
    pid = first['project_id']
    c = C.create_chapter(pid, 1)
    P.create_project(name='另一部作品')
    url = '/api/novel/project/list?summary=1&limit=1'
    update = client.put('/api/novel/chapter/' + c['chapter_id'], json={'draft_text': '最后一页'})
    assert update.status_code == 200
    tile = client.get(url).get_json()['data'][0]
    assert tile['project_id'] == pid and tile['chapters_count'] == 1
    assert tile['updated_at'] == update.get_json()['data']['updated_at']
    assert 'characters' not in tile and 'draft_text' not in tile
    assert client.get('/api/novel/project/'+pid).get_json()['data']['updated_at'] == first['updated_at']


@pytest.mark.parametrize('outcome', ['restart', 'exception', 'empty', 'success', 'markdown_error', 'start_error'])
def test_regenerate_publishes_only_complete_prose(client, monkeypatch, outcome):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.api import novel
    from app.services import chapter_agent

    if outcome == 'markdown_error':
        markdown = Mock(side_effect=OSError('Cannot write Markdown'))
        monkeypatch.setattr(C, 'save_structured_chapter_markdown', markdown)

    work = []
    def thread(*, target, daemon):
        if outcome == 'start_error':
            raise RuntimeError('Cannot launch')
        return SimpleNamespace(start=lambda: work.append(target))

    class OfflineAgent:
        def __init__(self, **options):
            self.request = options['chapter_request']

        def generate_chapter(self, chapter_id, progress_callback):
            progress_callback('drafting', 50, '处理中')
            if outcome == 'exception':
                raise RuntimeError('offline')
            result = C.get_chapter(chapter_id)
            result.update(title='新标题', draft_text='  ' if outcome == 'empty' else '新正文')
            return result

    monkeypatch.setattr(novel, 'threading', SimpleNamespace(Thread=thread))
    monkeypatch.setattr(chapter_agent, 'ChiefEditorAgent', OfflineAgent)
    book = P.create_project(name='海灯')
    book['narrative_config'] = {'style': '白描'}
    P.save_project(book)
    chapter = C.create_chapter(book['project_id'], 1)
    chapter.update(title='原标题', draft_text='作者原稿', summary='原摘要', word_count=4,
                   scenes=[{'name': '原场景'}], status='completed')
    C.save_chapter(chapter)
    cid = chapter['chapter_id']
    base = '/api/novel/chapter/' + cid
    start = client.post(base + '/regenerate', json={})
    assert start.status_code == (500 if outcome == 'start_error' else 200)
    assert C.get_chapter(cid)['draft_text'] == '作者原稿'
    if outcome == 'restart':
        TaskManager._instance = None
    elif outcome != 'start_error':
        assert client.post(base + '/regenerate', json={}).status_code == 409
        work[0]()
    final = client.get(base).get_json()['data']
    assert not final['generation_task_id']
    assert len(C.list_chapter_versions(cid)) == 1
    if outcome == 'markdown_error':
        markdown.assert_called_once()
    if outcome in ('success', 'markdown_error'):
        assert final['draft_text'] == '新正文' and final['status'] == 'completed'
        assert final['word_count'] == 3
        assert TaskManager().get_task(start.get_json()['data']['task_id']).status == TaskStatus.COMPLETED
        saved_book = P.get_project(book['project_id'])
        assert saved_book['status'] == 'ready'
        assert saved_book['chapters'].count(cid) == 1
    else:
        for key in ('draft_text', 'title', 'word_count', 'summary', 'scenes'):
            assert final[key] == chapter[key]
        assert final['status'] == 'failed'
    assert P.get_project(book['project_id'])['status'] != 'chapter_generating'


def test_another_windows_first_draft_cannot_be_overwritten_or_regenerated(client, monkeypatch):
    from types import SimpleNamespace
    from app.api import novel
    monkeypatch.setattr(novel, 'threading', SimpleNamespace(
        Thread=lambda **kwargs: SimpleNamespace(start=lambda: None)))
    book = P.create_project(name='红山')
    book['narrative_config'] = {'type': 'sci-fi'}
    P.save_project(book)
    c = C.create_chapter(book['project_id'], 1)
    base = '/api/novel/chapter/' + c['chapter_id']
    draft = dict(title='晚风', draft_text='请保留', summary='', base_updated_at=c['updated_at'])
    assert client.put(base + '/draft', json=draft).status_code == 200
    assert client.put(base, json={**draft, 'draft_saved_at': None}).status_code == 409
    assert client.post(base + '/regenerate', json={}).status_code == 409
    assert client.get(base + '/draft').get_json()['data']['draft_text'] == '请保留'
    assert not C.list_chapter_versions(c['chapter_id'])


def test_busy_chapter_cannot_be_rolled_back_or_confirmed_elsewhere(client):
    p = P.create_project()
    c = C.create_chapter(p['project_id'], 1)
    cid = c['chapter_id']
    version = C.save_chapter_version(cid)
    c.update(draft_text='工作中', generation_task_id=TaskManager().create_task('chapter_generation'))
    C.save_chapter(c)
    base = '/api/novel/chapter/' + cid
    assert client.post(base+'/version/'+version['version_id']+'/restore', json={}).status_code == 409
    assert client.post(base+'/confirm-state', json={}).status_code == 409
    assert C.get_chapter(cid)['draft_text'] == '工作中'


def test_library_indexes_only_saved_writing_and_refreshes_on_change(client):
    from app.repositories.timeline_repository import TimelineRepository

    book = P.create_project(name='北岸')
    pid = book['project_id']
    P.update_characters(pid, [{'name': '云舒', 'hidden_goal': '不索引私密备注'}])
    ch = C.create_chapter(pid, 1)
    ch.update(title='晚潮', draft_text='风吹过纸灯笼。A "quiet" quay. 100%_x', summary='内部摘要')
    C.save_chapter(ch)
    timeline = TimelineRepository()
    timeline.append_chapter_events(pid, ch, [{'event': '列车离站'}])
    client.put('/api/novel/chapter/' + ch['chapter_id'] + '/draft', json={
        'title': '暂存标题', 'summary': '', 'draft_text': '未发表内容', 'base_updated_at': ch['updated_at']})

    def titles(term):
        response = client.get('/api/novel/project/list', query_string={'summary': 1, 'q': term})
        assert response.status_code == 200
        assert 'draft_text' not in response.text and 'hidden_goal' not in response.text
        return [item['name'] for item in response.json['data']]

    for query in ['晚潮', '纸灯笼', '灯', '云舒', '列车离站', '"QUIET"', '%_x']:
        assert titles(query) == ['北岸'], query
    for query in ['未发表内容', '不索引私密备注', '内部摘要', '暂存标题', '100___', 'OR *']:
        assert titles(query) == []
    cache = Path(P.NOVEL_PROJECTS_DIR) / '.library-v1.sqlite3'
    assert cache.exists()
    cache.unlink()
    assert titles('纸灯笼') == ['北岸'] and cache.exists()
    ch.update(draft_text='海鸥飞远了')
    C.save_chapter(ch)
    assert titles('纸灯笼') == [] and titles('海鸥飞') == ['北岸']
    C.delete_chapter(ch['chapter_id'])
    assert titles('海鸥飞') == []
    P.delete_project(pid)
    assert titles('云舒') == []


def test_library_ignores_events_from_deleted_chapters_even_without_sqlite(client):
    from app.repositories.timeline_repository import TimelineRepository

    pid = P.create_project(name='南湾')['project_id']
    chapter = C.create_chapter(pid, 1)
    TimelineRepository().append_chapter_events(pid, chapter, [{'event': '不再发生的事'}])
    url = '/api/novel/project/list'
    query = {'summary': 1, 'q': '不再发生'}
    assert client.get(url, query_string=query).json['total'] == 1
    C.delete_chapter(chapter['chapter_id'])
    assert client.get(url, query_string=query).json['total'] == 0
    cache = Path(P.NOVEL_PROJECTS_DIR) / '.library-v1.sqlite3'
    cache.write_bytes(b'damaged cache')
    assert client.get(url, query_string=query).json['total'] == 0
    assert client.get(url, query_string={'summary': 1, 'q': '南湾'}).json['total'] == 1


def test_library_drops_orphan_chapters_from_cache(client):
    import sqlite3
    from contextlib import closing

    pid = P.create_project(name='北岸')['project_id']
    chapter = C.create_chapter(pid, 1)
    chapter['draft_text'] = '不可外传的正文'
    C.save_chapter(chapter)
    url = '/api/novel/project/list?summary=1&q=不可外传'
    assert client.get(url).json['total'] == 1
    P.delete_project(pid)
    assert client.get(url).json['total'] == 0
    # Only the cache assertion needs FTS5. Probe separately so a missing
    # production table on a supported build still fails this test.
    with closing(sqlite3.connect(':memory:')) as probe:
        try:
            probe.execute("CREATE VIRTUAL TABLE sample USING fts5(body, tokenize='trigram')")
        except sqlite3.OperationalError as exc:
            if str(exc) in ('no such module: fts5', 'no such tokenizer: trigram'):
                return
            raise
    cache = Path(P.NOVEL_PROJECTS_DIR) / '.library-v1.sqlite3'
    with closing(sqlite3.connect(cache)) as db:
        assert db.execute('SELECT count(*) FROM docs WHERE pid=?', (pid,)).fetchone() == (0,)
