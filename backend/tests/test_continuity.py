"""Synthetic book. No generation or shared library is needed."""
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from flask import Flask

from app import writing_store as store
from app.api import novel_bp
from app.api.novel import continuity  # Register routes before another suite mounts the blueprint.
from app.models import ChapterManager as C, NovelProjectManager as P
from app.services.continuity import CONTEXT_LIMIT, context_for_chapter


@pytest.fixture(params=['files', 'sqlite'] + (['postgres'] if os.getenv('FATELOOM_TEST_POSTGRES') else []))
def book(request, tmp_path, monkeypatch):
    from app.utils.llm_client import LLMClient

    monkeypatch.setattr(LLMClient, '__init__', lambda *a, **kw: pytest.fail('Unexpected model call'))
    root = tmp_path / '独立书库'
    monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(root / 'novel_projects'))
    monkeypatch.setattr(C, 'CHAPTERS_DIR', str(root / 'novel_chapters'))
    monkeypatch.setattr(store, 'current', None)
    dsn = ''
    if request.param == 'postgres':
        import psycopg2
        from psycopg2.extensions import make_dsn
        admin = psycopg2.connect(os.environ['FATELOOM_TEST_POSTGRES'])
        admin.autocommit = True
        schema = 'continuity_' + uuid4().hex
        with admin.cursor() as cur:
            cur.execute('CREATE SCHEMA ' + schema)

        def cleanup():
            with admin.cursor() as cur:
                cur.execute('DROP SCHEMA ' + schema + ' CASCADE')
            admin.close()

        request.addfinalizer(cleanup)
        dsn = make_dsn(os.environ['FATELOOM_TEST_POSTGRES'], options='-csearch_path=' + schema)
    store.configure(root, request.param, dsn)
    app = Flask(__name__)
    app.testing = True
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    client = app.test_client()
    pid = P.create_project('潮声')['project_id']
    url = f'/api/novel/project/{pid}/continuity'
    chapters = []
    for number, text in enumerate([
        '江秋化名青鸟，落脚南岸。钟上少了一根针。',
        '十年前，钟匠在北岸埋下铜钥匙。阿舟认出了失针。',
        '江秋才知道，钟匠是父亲。铜钥匙打开了钟。',
        '阿舟和江秋结盟，舍弃了旧钟。',
    ], 1):
        chapter = C.create_chapter(pid, number)
        chapter.update(draft_text=text, narrative_state_update={'timeline': [{'event': text}]})
        C.save_chapter(chapter)
        chapters.append(chapter)
    return SimpleNamespace(client=client, pid=pid, url=url, chapters=chapters, root=root,
                           context=lambda n, **kwargs: context_for_chapter(pid, n, **kwargs))


def fact(chapter, **kwargs):
    return dict({'chapter_id': chapter['chapter_id'], 'source_revision': chapter['updated_at'],
                 'character': '江秋', 'kind': 'alias', 'topic': '代号', 'value': '青鸟',
                 'quote': '江秋化名青鸟'}, **kwargs)


def save(book, version, fields, method='POST', suffix=''):
    res = book.client.open(book.url + suffix, method=method, json={'version': version, **fields})
    assert res.status_code == 200, res.json
    assert res.json['data']['version'] == version + 1
    return res.json['data']['entries']


def test_reveal_order_and_portable_memory(book):
    one, flashback, reveal, _ = book.chapters
    assert book.client.get(book.url).json['data'] == {'version': 0, 'entries': []}
    alias, = save(book, 0, fact(one))
    assert alias['status'] == 'confirmed' and alias['reveal_chapter'] == 1
    assert alias['chapter_id'] == one['chapter_id'] and alias['quote'] == '江秋化名青鸟'
    save(book, 1, fact(flashback, kind='event', character='钟匠', topic='十年前',
                       value='藏钥匙', quote='埋下铜钥匙'))
    entries = save(book, 2, fact(reveal, kind='secret', topic='身世', value='钟匠是父亲',
                                 quote='钟匠是父亲', reveal_chapter=4))
    assert book.context(1) == ''
    before = book.context(2)
    assert '江秋' in before and '青鸟' in before and one['chapter_id'] in before
    assert '藏钥匙' not in before and '十年前' not in before
    assert '藏钥匙' in book.context(3) and '父亲' not in book.context(4)
    assert '钟匠是父亲' in book.context(5)
    key = f'novel_projects/{book.pid}/memory/continuity.json'
    if db := store.current:
        assert db.get(key) and not (book.root / key).exists()
        store.configure(book.root, db.engine, db.dsn)
    else:
        assert (book.root / key).is_file()
    assert book.client.get(book.url).json['data']['entries'] == entries


def test_character_scope_never_follows_aliases_or_copies_quotes(book):
    one, _, three, four = book.chapters
    save(book, 0, fact(one))
    save(book, 1, fact(three, character='青鸟', kind='secret', topic='身世', value='父亲是钟匠', quote='钟匠是父亲'))
    save(book, 2, fact(four, character='江秋', kind='relationship', topic='阿舟', value='结盟',
                       quote=four['draft_text']))
    personal = book.context(5, character='江秋')
    assert '青鸟' in personal and '结盟' in personal
    assert '父亲' not in personal and '旧钟' not in personal
    assert '父亲' in book.context(5, character='青鸟')
    for name in ('江', '阿舟', '', '江秋 ', '江秋、青鸟'):
        assert book.context(5, character=name) == ''
    for number in (None, '5', True, 0):
        assert book.context(number) == ''


def test_invalid_evidence_never_writes(book):
    one, two, *_ = book.chapters
    foreign = C.create_chapter(P.create_project('另一本')['project_id'], 1)
    foreign['draft_text'] = one['draft_text']
    C.save_chapter(foreign)
    for body, status in [(fact(foreign), 404), (fact(one, chapter_id='../x'), 400),
                         (fact(one, quote='只在草稿中'), 400), (fact(one, quote='  '), 400),
                         (fact(two, quote='十年前', reveal_chapter=1), 400),
                         (fact(one, stage='resolved'), 400), (fact(one, kind='foreshadowing'), 400),
                         (fact(one, source_revision='other'), 409), (fact(one, status='confirmed'), 400)]:
        response = book.client.post(book.url, json={'version': 0, **body})
        assert response.status_code == status and not response.json['success']
    assert book.client.get(book.url).json['data']['version'] == 0


def test_source_edit_restore_delete_and_explicit_reconfirmation(book):
    chapter = book.chapters[0]
    chapter_id = chapter['chapter_id']
    original = C.save_chapter_version(chapter_id)
    entry, = save(book, 0, fact(chapter))
    url = '/api/novel/chapter/' + chapter_id
    revised = book.client.put(url, json={'draft_text': chapter['draft_text'] + '仍是化名。'}).json['data']
    assert not book.context(2)  # Even if the quoted substring survived.
    assert book.client.get(book.url).json['data']['entries'][0]['status'] == 'stale'
    suffix = '/' + entry['id']
    save(book, 1, fact(revised, value='青鸟仍是化名'), 'PUT', suffix)
    assert '仍是化名' in book.context(2)
    restored = C.restore_chapter_version(chapter_id, original['version_id'])
    assert not book.context(2)
    save(book, 2, fact(restored), 'PUT', suffix)
    assert '青鸟' in book.context(2)
    assert book.client.delete(url).status_code == 200
    assert not book.context(2)
    assert book.client.get(book.url).json['data']['entries'][0]['reason'] == 'missing'
    revoked, = save(book, 3, {}, 'DELETE', suffix)
    assert revoked['status'] == 'revoked'


def test_checkpoint_rollback_invalidates_secret(book):
    chapter = book.chapters[2]
    cid = chapter['chapter_id']
    url = '/api/novel/chapter/' + cid
    assert book.client.post(url + '/confirm-state', json={}).status_code == 200
    secret = dict(kind='secret', topic='身世', value='父亲是钟匠', quote='钟匠是父亲')
    save(book, 0, fact(C.get_chapter(cid), **secret))
    assert '父亲' in book.context(4)
    assert book.client.post(url + '/rollback-state', json={}).status_code == 200
    assert not book.context(4)
    assert book.client.get(book.url).json['data']['entries'][0]['reason'] == 'rolledBack'
    assert book.client.post(book.url, json=fact(C.get_chapter(cid), version=1, **secret)).status_code == 409


def test_author_reviews_conflicts_without_rewriting_earlier_chapters(book):
    one, two, *_ = book.chapters
    original = P.get_project(book.pid)
    location = dict(kind='location', topic='住处')
    first, = save(book, 0, fact(one, quote='南岸', value='南岸', **location))
    change = fact(two, quote='在北岸', value='北岸', **location)
    _, pending = save(book, 1, change)
    assert pending['status'] == 'pending' and pending['conflict_id'] == first['id']
    assert '北岸' not in book.context(3) and '南岸' in book.context(3)
    route = '/' + pending['id'] + '/review'
    assert book.client.post(book.url + route, json={'version': 1, 'decision': 'accept'}).status_code == 409
    _, ignored = save(book, 2, {'decision': 'ignore'}, suffix=route)
    assert ignored['status'] == 'ignored' and '北岸' not in book.context(3)
    assert book.client.post(book.url + route, json={'version': 3, 'decision': 'accept'}).status_code == 409
    *_, pending = save(book, 3, change)
    route = '/' + pending['id'] + '/review'
    *_, accepted = save(book, 4, {'decision': 'accept'}, suffix=route)
    assert accepted['status'] == 'confirmed'
    assert '北岸' not in book.context(2) and '南岸' in book.context(2)
    assert '北岸' in book.context(3) and '南岸' not in book.context(3)
    save(book, 5, {}, 'DELETE', '/' + accepted['id'])
    assert '北岸' not in book.context(3) and '南岸' in book.context(3)
    assert P.get_project(book.pid) == original and C.get_chapter(two['chapter_id']) == two


@pytest.mark.parametrize('changed_index', [0, 1])
def test_changed_evidence_on_either_side_blocks_acceptance(book, changed_index):
    one, two, *_ = book.chapters
    save(book, 0, fact(one))
    _, pending = save(book, 1, fact(two, quote='阿舟', value='阿舟'))
    chapter = book.chapters[changed_index]
    chapter['draft_text'] = '已改写。'
    C.save_chapter(chapter)
    result = book.client.post(book.url + '/' + pending['id'] + '/review', json={'version': 2, 'decision': 'accept'})
    assert result.status_code == 409
    assert '阿舟' not in book.context(3)
    assert book.client.get(book.url).json['data']['version'] == 2


@pytest.mark.parametrize('end', ['resolved', 'abandoned'])
def test_foreshadowing_history_does_not_spoil_or_reopen_a_closed_thread(book, end):
    thread = dict(kind='foreshadowing', topic='失针')
    for version, stage in enumerate(['planted', 'developed', end]):
        chapter = book.chapters[version]
        fields = fact(chapter, quote=chapter['draft_text'], value=f'线索{version}', stage=stage, **thread)
        *_, entry = save(book, version, fields)
        assert entry['status'] == 'confirmed'
    assert 'planted' in book.context(2) and '线索1' not in book.context(2)
    assert 'developed' in book.context(3) and '线索0' not in book.context(3)
    assert end in book.context(4) and '线索1' not in book.context(4)
    *_, reopened = save(book, 3, fact(book.chapters[3], quote='旧钟', value='重新寻针', stage='developed', **thread))
    assert reopened['status'] == 'pending' and reopened['conflict_id'] == entry['id']
    assert '重新寻针' not in book.context(5)
    save(book, 4, {'decision': 'accept'}, suffix='/' + reopened['id'] + '/review')
    assert '重新寻针' in book.context(5) and end not in book.context(5)


def test_context_budget_keeps_whole_attributed_facts(book):
    for index in range(12):
        save(book, index, fact(book.chapters[0], kind='knowledge', topic=f'发现{index}', value='秋' * 300))
    context = book.context(2)
    assert 0 < len(context) <= CONTEXT_LIMIT
    assert all(book.chapters[0]['chapter_id'] in line and '秋' * 300 in line for line in context.splitlines())


def test_portable_archive_reopens_in_fresh_sqlite(book, tmp_path, monkeypatch):
    from app.library_backup import create_backup, restore_backup, verify_backup
    from app.library_storage import export_tree, import_tree

    one, two, *_ = book.chapters
    save(book, 0, fact(one))
    original = save(book, 1, fact(two, value='阿舟', quote='阿舟'))
    source = book.root
    if store.current:
        source = tmp_path / '导出'
        export_tree(store.current, source)
    archive = tmp_path / '潮声.zip'
    manifest = create_backup(source, archive)
    key = f'novel_projects/{book.pid}/memory/continuity.json'
    assert key in manifest['files'] and verify_backup(archive) == manifest
    restored = tmp_path / '恢复'
    assert restore_backup(archive, restored) == manifest
    clone = tmp_path / '新书库'
    db = store.configure(clone, 'sqlite')
    import_tree(db, restored)
    monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(clone / 'novel_projects'))
    monkeypatch.setattr(C, 'CHAPTERS_DIR', str(clone / 'novel_chapters'))
    store.configure(clone, 'sqlite')
    assert book.client.get(book.url).json['data']['entries'] == original
    assert '青鸟' in book.context(3) and '阿舟' not in book.context(3)


def test_review_must_compare_against_current_fact(book):
    one, two, three, _ = book.chapters
    save(book, 0, fact(one))
    _, early = save(book, 1, fact(two, value='阿舟', quote='阿舟'))
    *_, late = save(book, 2, fact(three, value='钟匠', quote='钟匠'))
    save(book, 3, {'decision': 'accept'}, suffix='/' + early['id'] + '/review')
    # Accepting the first suggestion changed what should be compared against the second.
    response = book.client.post(book.url + '/' + late['id'] + '/review', json={'version': 4, 'decision': 'accept'})
    assert response.status_code == 409
    assert '阿舟' in book.context(4) and '钟匠' not in book.context(4)
    assert book.client.get(book.url).json['data']['entries'][-1]['reason'] == 'conflictChanged'


def test_missing_plant_requires_review_and_backfill_invalidates_it(book):
    one, two, *_ = book.chapters
    thread = dict(kind='foreshadowing', topic='失针')
    orphan, = save(book, 0, fact(two, stage='developed', quote='失针', value='发现失针', **thread))
    assert orphan['status'] == 'pending' and orphan['conflict'] == 'noPlant'
    assert not book.context(3)
    save(book, 1, fact(one, stage='planted', quote='少了一根针', value='少了一针', **thread))
    assert book.client.get(book.url).json['data']['entries'][0]['reason'] == 'conflictChanged'


def test_english_error_for_unverified_quote(book):
    response = book.client.post(book.url, headers={'Accept-Language': 'en'},
                                json=fact(book.chapters[0], version=0, quote='not in the text'))
    assert response.status_code == 400 and 'Quote not found' in response.json['error']
