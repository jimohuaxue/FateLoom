"""Run the same writing contracts on SQLite and an optional disposable PostgreSQL DB."""
from pathlib import Path
import os
import sqlite3
import uuid

import pytest
from flask import Flask

from app.api import novel_bp
from app.config import Config
from app.models import ChapterManager as C, NovelProjectManager as P, TaskManager


@pytest.fixture(params=['sqlite'] + (['postgres'] if os.getenv('FATELOOM_TEST_POSTGRES') else []))
def library(request, tmp_path, monkeypatch):
    from app import writing_store as store
    dsn = ''
    if request.param == 'postgres':
        import psycopg2
        from psycopg2.extensions import make_dsn
        admin = psycopg2.connect(os.environ['FATELOOM_TEST_POSTGRES'])
        admin.autocommit = True
        schema = 'test_' + uuid.uuid4().hex
        with admin.cursor() as cur:
            cur.execute('CREATE SCHEMA ' + schema)
        dsn = make_dsn(os.environ['FATELOOM_TEST_POSTGRES'], options='-csearch_path=' + schema)
    root = tmp_path / 'uploads'
    monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(root / 'novel_projects'))
    monkeypatch.setattr(C, 'CHAPTERS_DIR', str(root / 'novel_chapters'))
    monkeypatch.setattr(TaskManager, 'TASKS_DIR', str(root / 'task_states'))
    monkeypatch.setattr(TaskManager, '_instance', None)
    monkeypatch.setattr(Config, 'LOCAL_GRAPH_DIR', str(root / 'local_graphs'))
    monkeypatch.setattr(store, 'current', None)
    app = Flask(__name__)
    app.config['TESTING'] = True
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    try:
        db = store.configure(root, request.param, dsn)
        yield db, root, app.test_client()
    finally:
        if request.param == 'postgres':
            with admin.cursor() as cur:
                cur.execute('DROP SCHEMA ' + schema + ' CASCADE')
            admin.close()


def test_commit_rollback_and_reopen(library):
    from app import writing_store as store
    db, root, _ = library
    key = 'novel_projects/novel_a/novel_project.json'
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.put(key, '{"project_id":"novel_a"}')
            assert db.get(key)
            raise RuntimeError('interrupted write')
    assert db.get(key) is None
    db.put(key, '{"project_id":"novel_a", "name":"书"}')
    reopened = store.configure(root, db.engine, db.dsn)
    assert reopened.get(key) == db.get(key)
    assert not (root / key).exists()
    if db.engine == 'sqlite':
        with sqlite3.connect(root / 'fateloom.sqlite3') as conn:
            assert conn.execute('pragma journal_mode').fetchone()[0] == 'wal'
            assert conn.execute('pragma integrity_check').fetchone()[0] == 'ok'


def test_book_draft_history_graph_task_and_search(library):
    from app.services.local_graph_store import LocalGraphStore
    db, root, client = library
    pid = client.post('/api/novel/project', json={'name': '澄江'}).json['data']['project_id']
    book = P.get_project(pid)
    P.update_characters(pid, [{'name': '晴虹', 'secret': '隐藏内容'}])
    chapter = C.create_chapter(pid, 1)
    cid = chapter['chapter_id']
    route = '/api/novel/chapter/' + cid
    first = client.put(route, json={'draft_text': '清晨上海港', 'title': '江潮'}).json['data']
    draft = {'title': '副本', 'summary': '', 'draft_text': '未定内容', 'base_updated_at': first['updated_at']}
    assert client.put(route + '/draft', json=draft).status_code == 200
    assert client.get(route + '/draft').json['data']['draft_text'] == '未定内容'
    assert client.get(route + '/download').status_code == 200
    assert client.get(f'/api/novel/project/{pid}/manuscript').data.decode('utf-8-sig').count('清晨上海港') == 1
    assert C.list_chapter_versions(cid)
    assert C.list_chapters(pid)[0]['chapter_id'] == cid
    graph = LocalGraphStore()
    gid = graph.create_graph('江海')
    assert graph.get_graph_data(gid)['name'] == '江海'
    tid = TaskManager().create_task('manual')
    TaskManager().complete_task(tid, result={'ok': True})
    TaskManager._instance = None
    assert TaskManager().get_task(tid).result == {'ok': True}
    assert not list(root.rglob('*.json'))
    for term in ['上海港', '晴虹', '澄江', '潮', '']:
        response = client.get('/api/novel/project/list', query_string={'summary': 1, 'q': term})
        assert response.json['total'] == 1 and response.json['data'][0]['chapters_count'] == 1
        assert '清晨上海港' not in response.text
    for term in ['隐藏内容', '未定内容', '%_']:
        assert P.search_projects(term, library=True)['total'] == 0
    assert db.get(f'novel_chapters/{cid}/chapter.json')
    assert client.delete(route).status_code == 200
    assert C.get_chapter(cid) is None and not C.list_chapter_versions(cid)
    assert P.delete_project(pid) and not P.get_project(pid)
    graph.delete_graph(gid)
    with pytest.raises(FileNotFoundError):
        graph.get_graph_data(gid)


def test_confirmation_all_or_nothing_and_rollback(library, monkeypatch):
    from app.api.novel import utils
    from app.services.longform_timeline_store import LongformTimelineStore as Legacy
    db, root, client = library
    pid = P.create_project('归途')['project_id']
    old = P.get_project(pid)
    chapter = C.create_chapter(pid, 1)
    cid = chapter['chapter_id']
    chapter.update(narrative_state_update={'timeline': [{'event': '雨停出发'}],
                                            'character_states': [{'name': '甲', 'current_goal': '回家'}]})
    C.save_chapter(chapter)
    def interrupt(*args, **kwargs):
        raise RuntimeError('timeline failed')
    confirm = f'/api/novel/chapter/{cid}/confirm-state'
    project = f'/api/novel/project/{pid}'
    with monkeypatch.context() as patch:
        patch.setattr(utils.timeline_repo, 'append_chapter_events', interrupt)
        assert client.post(confirm, json={}).status_code == 500
    assert P.get_project(pid) == old and C.get_chapter(cid) == chapter
    assert not list(root.rglob('manifest_*'))
    with db.transaction(write=False):
        assert not db.query("SELECT 1 FROM fl_documents WHERE kind='state'")
    monkeypatch.setattr(Legacy, 'replace_chapter_events', lambda *a: pytest.fail('legacy write'))
    monkeypatch.setattr(Legacy, 'fetch_project_events', lambda *a: pytest.fail('legacy read'))
    result = client.post(confirm, json={})
    assert result.status_code == 200, result.json
    checkpoint = Path(result.json['data']['checkpoint']['manifest']).stem
    assert client.get(project + '/checkpoints').status_code == 200
    assert client.get(project + f'/checkpoint/{checkpoint}/diff').status_code == 200
    assert client.get(project + '/timeline').json['data']['events'][0]['event'] == '雨停出发'
    assert P.search_projects('雨停出发', library=True)['total'] == 1
    assert client.post(project + f'/checkpoint/{checkpoint}/rollback', json={'target_version':'before'}).status_code == 200
    assert client.get(project + '/timeline').json['data']['events'] == []
    assert P.search_projects('雨停出发', library=True)['total'] == 0
    assert P.get_project(pid)['narrative_state'] == old['narrative_state']
    assert not list(root.rglob('*.json'))


def test_bootstrap_chooses_one_store_and_preserves_existing_books(tmp_path, monkeypatch):
    from app import writing_store as store
    monkeypatch.setattr(store, 'current', None)
    existing = tmp_path / 'existing'
    project = existing / 'novel_projects/novel_old/novel_project.json'
    project.parent.mkdir(parents=True)
    project.write_text('{"project_id":"novel_old"}')
    assert store.configure(existing, 'auto') is None
    with pytest.raises(RuntimeError, match='migrat'):
        store.configure(existing, 'sqlite')
    assert not (existing / 'fateloom.sqlite3').exists()
    empty = tmp_path / 'new'
    assert store.configure(empty, 'auto').engine == 'sqlite'
    with pytest.raises(RuntimeError):
        store.configure(empty, 'files')
    with pytest.raises(RuntimeError):
        store.configure(empty, 'postgres', 'unused')
    with pytest.raises(ValueError):
        store.configure(tmp_path / 'server', 'postgres')
    (empty / 'fateloom.sqlite3').unlink()
    with pytest.raises(RuntimeError):
        store.configure(empty, 'auto')


def test_actual_app_defaults_to_sqlite_and_reports_storage(tmp_path):
    import subprocess
    import sys
    env = dict(os.environ, FATELOOM_DATA_DIR=str(tmp_path), FATELOOM_LOG_DIR=str(tmp_path / 'logs'),
               FATELOOM_UPLOAD_FOLDER=str(tmp_path / 'uploads'), FATELOOM_STORAGE='auto',
               LLM_API_KEY='', TIMELINE_DATABASE_URL='none')
    (tmp_path / '.env').touch()
    subprocess.run([sys.executable, '-c', """
from app import create_app
from app.config import Config
from pathlib import Path
c = create_app().test_client()
assert c.get('/api/system/status').json['data']['database']['label'] == 'sqlite'
assert c.get('/api/settings').json['data']['storage_engine'] == 'sqlite'
assert c.post('/api/novel/project', json={'name':'试读'}).status_code == 200
assert (Path(Config.UPLOAD_FOLDER) / 'fateloom.sqlite3').is_file()
assert not list(Path(Config.UPLOAD_FOLDER).rglob('novel_project.json'))
assert create_app().test_client().get('/api/novel/project/list').json['count'] == 1
"""], env=env, cwd=Path(__file__).resolve().parents[1], check=True)


def test_legacy_pg_replacement_is_atomic(library, monkeypatch):
    from app.services.longform_timeline_store import LongformTimelineStore as Legacy
    db, _, _ = library
    if db.engine != 'postgres':
        pytest.skip('Requires an isolated PostgreSQL schema')
    monkeypatch.setattr(Config, 'TIMELINE_DATABASE_URL', db.dsn)
    monkeypatch.setattr(Legacy, '_schema_ready', False)
    first = dict(event_id='prior', chapter_number=1, event='旧事', created_at='2025-10-01')
    assert Legacy.replace_chapter_events('book', 'one', [first])
    broken = dict(first, event_id='invalid', chapter_number='not-a-number')
    assert not Legacy.replace_chapter_events('book', 'one', [dict(first, event_id='new'), broken])
    assert [e['event_id'] for e in Legacy.fetch_project_events('book')] == ['prior']


def test_portable_roundtrip_and_reject_bad_sources(library, tmp_path):
    from app import writing_store as store
    from app.library_storage import export_tree, import_tree
    db, root, client = library
    pid = P.create_project('星河')['project_id']
    chapter = C.create_chapter(pid, 1)
    cid = chapter['chapter_id']
    chapter['draft_text'] = '雨后看霓虹'
    C.save_chapter(chapter)
    C.save_chapter_version(cid)
    folder = root / 'novel_projects' / pid / 'files'
    (folder / 'old.txt').write_text('小说素材', encoding='utf-8')
    (root / '.env').write_text('excluded')
    exported = tmp_path / 'exported'
    count = export_tree(db, exported)
    assert count >= 3 and not (exported / '.env').exists()
    assert (exported / 'novel_projects' / pid / 'files' / 'old.txt').read_text(encoding='utf-8') == '小说素材'
    restore = store.Store(tmp_path / 'clone', 'sqlite')
    assert import_tree(restore, exported) == count
    key = f'novel_chapters/{cid}/chapter.json'
    assert db.get(key) == restore.get(key)
    with pytest.raises(ValueError):
        import_tree(restore, exported)
    (exported / key).write_text('{broken')
    empty = store.Store(tmp_path / 'empty', 'sqlite')
    with pytest.raises(ValueError):
        import_tree(empty, exported)
    assert empty.get(f'novel_projects/{pid}/novel_project.json') is None


def test_cannot_bind_live_server_database_to_unrelated_uploads(library, tmp_path):
    from app import writing_store as store
    db, root, _ = library
    if db.engine != 'postgres':
        pytest.skip('Requires PostgreSQL')
    pid = P.create_project('不能丢失')['project_id']
    with pytest.raises(RuntimeError, match='mount'):
        store.configure(tmp_path / 'different', 'postgres', db.dsn)
    assert P.get_project(pid)['name'] == '不能丢失'


def test_concurrent_update_only_one_revision_survives(library):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    db, root, client = library
    pid = P.create_project('合写')['project_id']
    chapter = C.create_chapter(pid, 1)
    barrier = Barrier(2)
    def update(text):
        with client.application.test_client() as other:
            barrier.wait(timeout=5)
            return other.put('/api/novel/chapter/' + chapter['chapter_id'], json={
                'draft_text': text, 'base_updated_at': chapter['updated_at']}).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(update, ['甲稿', '乙稿'])) == [200, 409]
    assert C.get_chapter(chapter['chapter_id'])['draft_text'] in ('甲稿', '乙稿')
    assert len(C.list_chapter_versions(chapter['chapter_id'])) == 1


def test_relocated_style_assets_use_the_restored_directory(library):
    import json
    from app.services import style_controller as styles
    db, root, client = library
    pid = P.create_project('航海')['project_id']
    ref = 'style_ref_abcdef'
    folder = root / 'novel_projects' / pid / 'style/controller/references'
    (folder / 'texts').mkdir(parents=True)
    (folder / 'files').mkdir()
    (folder / 'texts' / (ref + '.txt')).write_text('还原的样本', encoding='utf-8')
    payload = {'reference_id': ref, 'stored_filename': 'source.txt',
               'path': '/old/path/source.txt', 'text_path': '/old/path/' + ref + '.txt'}
    (folder / (ref + '.json')).write_text(json.dumps(payload), encoding='utf-8')
    data = styles._read_manifest(pid, ref)
    assert styles._load_reference_text(data) == '还原的样本'
    assert Path(data['path']) == folder / 'files/source.txt'


def test_cli_validates_paths_before_migration(tmp_path):
    import subprocess
    import sys
    legacy = tmp_path / 'legacy'
    legacy.mkdir()
    (legacy / 'keep').write_text('original')
    env = dict(os.environ, FATELOOM_DATA_DIR=str(tmp_path))
    result = subprocess.run([sys.executable, '-I', 'library.py', '--uploads', str(legacy),
                             'migrate', str(legacy), '--backup', str(tmp_path / 'new.zip'),
                             '--to', 'sqlite'], env=env, capture_output=True, text=True,
                            cwd=Path(__file__).resolve().parents[1])
    assert result.returncode != 0 and 'new directory' in result.stderr
    assert (legacy / 'keep').read_text() == 'original' and not (tmp_path / 'new.zip').exists()


def test_switching_to_unsupported_schema_does_not_write_files(library):
    from app import writing_store as store
    db, root, _ = library
    with db.transaction():
        db.query('UPDATE fl_schema SET version=999')
    with pytest.raises(RuntimeError, match='Unsupported'):
        store.configure(root, db.engine, db.dsn)
    assert not list(root.rglob('*.json'))


def test_deleted_chapter_removes_timeline_from_state_and_search(library):
    db, root, client = library
    pid = P.create_project('归航')['project_id']
    chapter = C.create_chapter(pid, 1)
    route = '/api/novel/chapter/' + chapter['chapter_id']
    chapter['narrative_state_update'] = {'timeline': [{'event': '母船返航'}]}
    C.save_chapter(chapter)
    assert client.post(route + '/confirm-state', json={}).status_code == 200
    assert client.delete(route).status_code == 200
    assert client.get(f'/api/novel/project/{pid}/timeline').json['data']['events'] == []
    assert P.search_projects('母船返航', library=True)['total'] == 0


def test_backup_refuses_to_hide_missing_attachments(library, tmp_path):
    import io
    db, root, client = library
    project = P.create_project('东海')
    pid = project['project_id']
    response = client.post('/api/novel/project/' + pid + '/upload', data={
        'files': (io.BytesIO('海上的风'.encode()), '海风.txt')})
    assert response.status_code == 200
    assert P.get_project(pid)['files'][0]['filename'] == '海风.txt'
    original = next((root / 'novel_projects' / pid / 'files').iterdir())
    original.unlink()
    from app.library_storage import export_tree
    with pytest.raises(ValueError, match='attachment'):
        export_tree(db, tmp_path / 'extract')


def test_rolling_back_sql_upload_does_not_publish_uncommitted_files(library, monkeypatch):
    import io
    from app.utils.file_parser import FileParser
    from app.library_storage import export_tree
    db, root, client = library
    pid = P.create_project('失效上传')['project_id']
    def fail(path):
        raise ValueError('parser stopped')
    monkeypatch.setattr(FileParser, 'extract_text', fail)
    result = client.post('/api/novel/project/' + pid + '/upload', data={
        'files': (io.BytesIO(b'not a PDF'), 'draft.pdf')})
    assert result.status_code == 500
    assert not P.get_project(pid)['files']
    assert not list((root / 'novel_projects' / pid / 'files').iterdir())
    archive = root.parent / 'export'
    export_tree(db, archive)
    assert not list(archive.rglob('*.pdf'))


def test_rollback_hides_uncommitted_tasks_and_resets_status(library):
    db, _, _ = library
    manager = TaskManager()
    owned = manager.create_task('previous')
    with pytest.raises(RuntimeError, match='abort'):
        with db.transaction():
            fresh = manager.create_task('new')
            manager.mark_task_active(fresh)
            manager.complete_task(owned, result={'partial': 'data'})
            raise RuntimeError('abort')
    assert not manager.get_task(fresh) and not manager.is_task_active(fresh)
    assert manager.get_task(owned).status.value == 'pending'
    assert manager.get_task(owned).result is None


def test_readiness_checks_active_library_without_model_calls(library, monkeypatch):
    from app.api import system_bp, system
    db, _, _ = library
    app = Flask(__name__)
    app.register_blueprint(system_bp, url_prefix='/api/system')
    app.config['TESTING'] = True
    monkeypatch.setattr(system, '_llm_status', lambda: pytest.fail('readiness must stay local'))
    client = app.test_client()
    response = client.get('/api/system/ready')
    assert response.status_code == 200 and response.json['storage'] == db.engine
    with db.transaction():
        db.query("UPDATE fl_identity SET uuid='unrelated' WHERE id=1")
    response = client.get('/api/system/ready')
    assert response.status_code == 503 and response.json['status'] == 'unavailable'
    assert 'unrelated' not in response.text


def test_failed_generation_reservation_creates_no_empty_chapter(library, monkeypatch):
    _, _, client = library
    project = P.create_project('远海')
    project['narrative_config'] = {'style': '日记'}
    P.save_project(project)
    pid = project['project_id']

    def interrupt(*args, **kwargs):
        raise RuntimeError('task persistence failed')

    monkeypatch.setattr(TaskManager, 'create_task', interrupt)
    response = client.post('/api/novel/chapter/generate', json={'project_id': pid, 'chapter_request': {}})
    assert response.status_code == 500
    assert C.list_chapters(pid) == []
    assert P.get_project(pid) == project


def test_multiple_uploads_retain_the_complete_source(library):
    import io
    db, root, client = library
    pid = P.create_project('孤岛')['project_id']
    for material in ['第一份小说设定', '第二份小说设定']:
        result = client.post(f'/api/novel/project/{pid}/upload', data={
            'files': (io.BytesIO(material.encode()), '设定.txt')})
        assert result.status_code == 200
    text = P.get_extracted_text(pid)
    assert '第一份小说设定' in text and '第二份小说设定' in text
    assert P.get_project(pid)['total_text_length'] == len(text)
    assert len({f['saved_filename'] for f in P.get_project(pid)['files']}) == 2


def test_sql_delete_only_releases_assets_after_commit(library):
    db, root, client = library
    pid = P.create_project('旧书')['project_id']
    file = root / 'novel_projects' / pid / 'files' / 'paper.txt'
    file.write_text('keep on rollback')
    cid = C.create_chapter(pid, 1)['chapter_id']
    C.save_agent_log(cid, {'opaque': 'test'})
    logs = root / 'novel_chapters' / cid / 'logs'
    with pytest.raises(ValueError):
        with db.transaction():
            P.delete_project(pid)
            raise ValueError('cancel')
    assert file.is_file() and logs.is_dir() and P.get_project(pid)
    assert client.delete('/api/novel/project/' + pid).status_code == 200
    assert not file.exists() and not logs.exists() and not P.get_project(pid)


def test_runtime_storage_settings_override_old_dotenv(tmp_path):
    import subprocess
    import sys
    (tmp_path / '.env').write_text('FATELOOM_STORAGE=files\nFATELOOM_DATABASE_URL=unused\n'
                                   'FATELOOM_UPLOAD_FOLDER=old/path\nTIMELINE_DATABASE_URL=legacy\n')
    env = dict(os.environ, FATELOOM_DATA_DIR=str(tmp_path), FATELOOM_STORAGE='postgres',
               FATELOOM_DATABASE_URL='host=verified', FATELOOM_UPLOAD_FOLDER=str(tmp_path / 'selected'),
               TIMELINE_DATABASE_URL='none')
    script = ("from app.config import Config as C; assert C.STORAGE == 'postgres'; "
              "assert C.DATABASE_URL == 'host=verified'; assert not C.TIMELINE_DATABASE_URL; "
              "assert C.UPLOAD_FOLDER.endswith('selected')")
    subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1], env=env, check=True)


def test_sql_backup_retains_legacy_supplementary_files(library, tmp_path):
    from app.library_storage import export_tree, import_tree
    db, root, client = library
    old = tmp_path / 'old'
    novel = old / 'novel_projects/novel_legacy'
    novel.mkdir(parents=True)
    (novel / 'novel_project.json').write_text('{"project_id":"novel_legacy"}')
    extra = novel / 'outline' / 'early-notes.md'
    extra.parent.mkdir()
    extra.write_text('第一次大纲', encoding='utf-8')
    import_tree(db, old)
    new = tmp_path / 'export'
    export_tree(db, new)
    assert (new / extra.relative_to(old)).read_text(encoding='utf-8') == '第一次大纲'


def test_sql_paging_does_not_deserialize_the_entire_library(library, monkeypatch):
    import json
    from app import writing_store as store
    db, _, _ = library
    ids = [P.create_project('山海' + str(n))['project_id'] for n in range(5)]
    decoded = []
    original = json.loads
    def record(payload, *args, **kwargs):
        value = original(payload, *args, **kwargs)
        if isinstance(value, dict) and value.get('project_id'):
            decoded.append(value['project_id'])
        return value
    monkeypatch.setattr(store.json, 'loads', record)
    page = db.books('山海', 1, 2, True)
    assert page['total'] == 5 and page['has_more']
    assert [b['project_id'] for b in page['data']] == ids[-2:-4:-1]
    assert len(decoded) == 2
    assert db.books('', 12, 2, True)['total'] == 5


def test_running_library_cannot_use_a_detached_assets_directory(library):
    db, root, client = library
    pid = P.create_project('未落幕')['project_id']
    marker = root / '.fateloom-library'
    marker.rename(root / 'detached')
    with pytest.raises(RuntimeError, match='mount'):
        P.get_project(pid)
    assert not marker.exists()


@pytest.mark.skipif(os.name != 'posix', reason='POSIX permissions')
def test_private_restored_sql_library(tmp_path, monkeypatch):
    from app import writing_store
    from app.library_backup import create_backup
    from library import restore
    monkeypatch.setattr(writing_store, 'current', None)
    old = tmp_path / 'legacy'
    old.mkdir()
    snapshot = tmp_path / 'book.zip'
    create_backup(old, snapshot)
    dest = tmp_path / 'desktop'
    restore(snapshot, dest, 'sqlite')
    assert not dest.stat().st_mode & 0o077


def test_roundtrip_between_desktop_and_server(library, tmp_path, monkeypatch):
    from app import writing_store as store
    from library import backup, restore
    import io
    import psycopg2
    from psycopg2.extensions import make_dsn
    db, root, client = library
    if db.engine != 'sqlite' or not os.getenv('FATELOOM_TEST_POSTGRES'):
        pytest.skip('One SQLite source with an isolated PostgreSQL target required')
    pid = P.create_project('渡口')['project_id']
    source = client.post('/api/novel/project/' + pid + '/upload', data={
        'files': (io.BytesIO('故乡的海岸'.encode()), '故乡.txt')})
    assert source.status_code == 200
    cid = C.create_chapter(pid, 1)['chapter_id']
    route = '/api/novel/chapter/' + cid
    payload = {'draft_text': '暮色渡江', 'narrative_state_update': {'timeline': [{'event': '归乡'}]}}
    assert client.put(route, json=payload).status_code == 200
    assert client.post(route + '/confirm-state', json={}).status_code == 200
    from app import chapter_usage as usage
    from app.services.continuity import context_for_chapter
    from types import SimpleNamespace
    project = '/api/novel/project/' + pid
    policy = {'budget':'0.001','stages':{'planning': {'input':'1','output':'5'}}}
    assert client.put(project + '/pricing', json=policy).status_code == 200
    with usage.track(pid, cid, 'generate'), usage.stage('planning'):
        with usage.measure({'model':'offline'}, False) as observe:
            observe(SimpleNamespace(usage={'prompt_tokens':10, 'completion_tokens':20}))
    event = {'chapter_id':cid, 'source_revision':C.get_chapter(cid)['updated_at'], 'version':0,
             'kind':'event','quote':'暮色渡江','character':'江秋','topic':'返乡','value':'渡江回家'}
    assert client.post(project + '/continuity', json=event).status_code == 200
    assert '渡江回家' in context_for_chapter(pid, 2)
    book = tmp_path / 'book.zip'
    backup(root, book)
    target = tmp_path / 'server'
    admin = psycopg2.connect(os.environ['FATELOOM_TEST_POSTGRES'])
    admin.autocommit = True
    schema = 'transfer_' + uuid.uuid4().hex
    with admin.cursor() as cur:
        cur.execute('CREATE SCHEMA ' + schema)
    try:
        dsn = make_dsn(os.environ['FATELOOM_TEST_POSTGRES'], options='-csearch_path=' + schema)
        monkeypatch.setenv('FATELOOM_TARGET_DATABASE_URL', dsn)
        monkeypatch.setattr(Config, 'DATABASE_URL', dsn)
        restore(book, target, 'postgres')
        server = store.configure(target, 'postgres', dsn)
        assert server.books('暮色渡江', 0, 1, True)['total'] == 1
        with pytest.raises(RuntimeError, match='mount'):
            restore(book, tmp_path / 'second', 'postgres')
        assert not (tmp_path / 'second').exists()
        second = tmp_path / 'server.zip'
        backup(target, second)
        desktop = tmp_path / 'desktop'
        restore(second, desktop, 'sqlite')
        copy = store.configure(desktop, 'sqlite')
        def snapshot(handle):
            with handle.transaction(write=False):
                return handle.query('SELECT doc_key, payload FROM fl_documents ORDER BY doc_key')
        assert snapshot(db) == snapshot(server) == snapshot(copy)
        assert next(desktop.rglob('files/*.txt')).read_bytes() == '故乡的海岸'.encode()
        monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(desktop / 'novel_projects'))
        monkeypatch.setattr(C, 'CHAPTERS_DIR', str(desktop / 'novel_chapters'))
        assert '渡江回家' in context_for_chapter(pid, 2)
        assert client.get(route + '/usage').get_json()['data']['totals'] == {'CNY':'0.00011'}
        assert client.get(project + '/pricing').get_json()['data']['budget'] == '0.001'
        assert client.post(route + '/rollback-state', json={}).status_code == 200
        assert '渡江回家' not in context_for_chapter(pid, 2)
        assert client.get(route + '/usage').get_json()['data']['calls'] == 1
        assert C.get_chapter(cid)['draft_text'] == '暮色渡江'
    finally:
        with admin.cursor() as cur:
            cur.execute('DROP SCHEMA ' + schema + ' CASCADE')
        admin.close()


def test_loss_of_server_marker_cannot_make_a_valid_empty_backup(tmp_path, monkeypatch):
    from library import backup
    source = tmp_path / 'empty'
    source.mkdir()
    monkeypatch.setattr(Config, 'STORAGE', 'postgres')
    with pytest.raises(RuntimeError, match='identity'):
        backup(source, tmp_path / 'silent.zip')
    assert not (tmp_path / 'silent.zip').exists()


def test_regeneration_cannot_supersede_a_newer_saved_revision(library, monkeypatch):
    from types import SimpleNamespace
    from app.api import novel
    _, _, client = library
    pending = []
    monkeypatch.setattr(novel, 'threading', SimpleNamespace(
        Thread=lambda **options: SimpleNamespace(start=lambda: pending.append(options['target']))))
    book = P.create_project('渡口')
    book['narrative_config'] = {'style': '白描'}
    P.save_project(book)
    chapter = C.create_chapter(book['project_id'], 1)
    base = '/api/novel/chapter/' + chapter['chapter_id']
    earlier = client.get(base).get_json()['data']['updated_at']
    current = client.put(base, json={'base_updated_at': earlier, 'draft_text': '另一窗口保存的新稿'}).get_json()['data']
    versions = C.list_chapter_versions(chapter['chapter_id'])
    for stale in (earlier, None):
        response = client.post(base + '/regenerate', json={'base_updated_at': stale})
        assert response.status_code == 409
        assert not pending and not TaskManager().list_tasks()
        assert C.get_chapter(chapter['chapter_id']) == current
        assert C.list_chapter_versions(chapter['chapter_id']) == versions
    assert client.post(base + '/regenerate', json={'base_updated_at': current['updated_at']}).status_code == 200
    assert len(pending) == 1


def test_chapter_usage_survives_reopen_and_is_removed_with_chapter(library):
    from app import chapter_usage as usage, writing_store as store
    db, root, client = library
    pid = P.create_project('渡口')['project_id']
    chapter = C.create_chapter(pid, 1)
    cid = chapter['chapter_id']
    endpoint = '/api/novel/chapter/' + cid
    policy = {'budget':'0.001', 'stages': {'chat': {'input':'2', 'output':'3'}}}
    assert client.put(f'/api/novel/project/{pid}/pricing', json=policy).status_code == 200
    with usage.track(pid,cid,'chat'), usage.stage('chat'):
        with usage.measure({'model':'test'}, False) as observe:
            from types import SimpleNamespace
            observe(SimpleNamespace(usage={'prompt_tokens':200, 'completion_tokens':250}))
    assert not usage.ledger_path(cid).exists()
    db = store.configure(root, db.engine, db.dsn)
    summary = client.get(endpoint + '/usage').get_json()['data']
    assert summary['totals'] == {'CNY':'0.00115'} and summary['over_budget']
    assert C.get_chapter(cid)['updated_at'] == chapter['updated_at']
    assert client.delete(endpoint).status_code == 200
    assert client.get(endpoint + '/usage').status_code == 404
    assert db.get(f'novel_chapters/{cid}/usage.json') is None


def test_process_dies_inside_four_writing_tasks(library, tmp_path):
    import subprocess
    import sys
    db, root, _ = library
    project = Path(__file__).resolve().parents[2]
    profile = tmp_path / '临时 写作库'
    profile.mkdir()
    (profile / '.env').touch()
    env = dict(os.environ, FATELOOM_DATA_DIR=str(profile), FATELOOM_UPLOAD_FOLDER=str(root),
               FATELOOM_LOG_DIR=str(profile / 'logs'), FATELOOM_STORAGE=db.engine,
               FATELOOM_DATABASE_URL=db.dsn, LOCAL_GRAPH_DIR='', TIMELINE_DATABASE_URL='none',
               LLM_API_KEY='', LLM_BOOST_API_KEY='', FLASK_DEBUG='false')
    program = """
import os, sys
sys.path[:0] = sys.argv[1:3]
from app import create_app
from interruption_fixture import install, verify_restart
app = create_app()
first = sys.argv[3] == 'start'
state = install(app, first)
if first:
    os._exit(73)  # Abandon all four live worker threads, no cleanup hooks.
verify_restart(app.test_client(), state)
"""
    for action, expected in [('start', 73), ('reopen', 0)]:
        run = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', '-c', program,
                              str(project / 'backend'), str(project / 'scripts/windows'), action],
                             cwd=profile, env=env, capture_output=True, text=True, timeout=85)
        assert run.returncode == expected, run.stderr[-1300:]


def test_rewrite_discard_and_author_save(library,monkeypatch):
    from app.utils.llm_client import LLMClient
    db, root, client = library
    pid = P.create_project('选择段落')['project_id']
    chapter = C.create_chapter(pid, 1)
    cid = chapter['chapter_id']
    original = '江秋回来。\n\n渡口有船。'
    chapter.update(status='completed',draft_text=original)
    C.save_chapter(chapter)
    api = '/api/novel/chapter/'+cid
    payload = {'project_id':pid,'base_updated_at':chapter['updated_at'],'draft_saved_at':None,
               'start':0,'selection':original}
    monkeypatch.setattr(LLMClient, '__init__', lambda *a,**kw:None)
    def rewrite(*args,**kw):
        # A second reader must see the saved text throughout the model request.
        assert C.get_chapter(cid)['draft_text']==original
        return {'paragraphs':['江秋回到了渡口。','不采纳的候选段落']}
    monkeypatch.setattr(LLMClient,'chat_json',rewrite)
    data = client.post(api+'/rewrite',json=payload).json['data']
    assert C.get_chapter(cid)['updated_at']==chapter['updated_at']
    assert not C.list_chapter_versions(cid)
    revised = data['paragraphs'][0]+'\n\n渡口有船。'
    args = dict(base_updated_at=chapter['updated_at'],draft_text=revised,title='潮声',summary='')
    stamp = client.put(api+'/draft',json=args).json['data']['saved_at']
    assert client.post(api+'/rewrite',json=payload).status_code==409
    export = '/api/novel/project/'+pid+'/manuscript'
    assert original in client.get(export).text
    assert client.put(api,json={**args, 'draft_saved_at':stamp}).status_code==200
    assert client.get(api+'/draft').json['data'] is None
    assert client.post(api+'/rewrite',json=payload).status_code==409
    version,=C.list_chapter_versions(cid)
    assert C.get_chapter_version(cid,version['version_id'])['draft_text']==original
    for fmt in ('txt','md'):
        content=client.get(export+'?format='+fmt).text
        assert revised in content and '不采纳的候选段落' not in content
