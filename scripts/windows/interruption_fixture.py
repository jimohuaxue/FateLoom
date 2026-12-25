"""Offline fault injection for disposable test processes only. Never ship this module."""
import json
import os
from pathlib import Path
import threading
import time

from flask import request

from app.models import ChapterManager as Chapters, NovelProjectManager as Books, TaskManager
from app.services.local_graph_store import LocalGraphNode, LocalGraphStore
from app.utils.llm_client import LLMClient


ORIGINAL = '渡船离岸时，林光还站在雨里。'
DRAFT = '第二章的暂存稿，尚未采纳。'
CARDS = [{'name': '林光', 'role': '主角'}]
CONFIG = {'style': '白描'}
NARRATIVE = {
    'character_states': [{'name': '林光', 'current_emotion': '担心', 'current_goal': '找信'}],
    'foreshadowing': [{'id': 'clue1', 'description': '一枚邮戳'}],
    'timeline': [{'event': '渡船离岸'}],
    'reader_known_facts': ['寄信人尚未露面'],
}
STAGES = {
    'graph': ('build-graph', 'graph_build_task_id'),
    'characters': ('characters/generate', 'character_generation_task_id'),
    'config': ('narrative-config/generate', 'narrative_config_task_id'),
}


def prepare(client):
    graph = LocalGraphStore()
    gid = graph.create_graph('渡口')
    record = graph._load_graph(gid)
    record['nodes'] = [LocalGraphNode('person', '林光', ['Entity', 'Person']).to_dict()]
    graph._save_graph(record)
    cases = []
    for stage in [*STAGES, 'chapter']:
        book = Books.create_project('渡口 · ' + stage)
        pid = book['project_id']
        Books.save_extracted_text(pid, ORIGINAL)
        book.update(graph_id=gid, characters=CARDS, narrative_config=CONFIG)
        case = dict(stage=stage, project=pid, page='/novel/' + pid)
        if stage == 'chapter':
            first = Chapters.create_chapter(pid, 1)
            first.update(title='渡口', draft_text=ORIGINAL, word_count=len(ORIGINAL), status='completed',
                         narrative_state_update=NARRATIVE)
            Chapters.save_chapter(first)
            second = Chapters.create_chapter(pid, 2)
            book['chapters'] = [first['chapter_id'], second['chapter_id']]
            draft = '/api/novel/chapter/' + second['chapter_id'] + '/draft'
            assert client.put(draft, json=dict(title='来信', draft_text=DRAFT, summary='',
                                               base_updated_at=second['updated_at'])).status_code == 200
            cid = first['chapter_id']
            case.update(chapter=cid, draft=draft, page=f'/novel/{pid}/chapter/{cid}/review',
                        endpoint=f'/api/novel/chapter/{cid}/regenerate')
        else:
            case['endpoint'] = f'/api/novel/project/{pid}/{STAGES[stage][0]}'
        Books.save_project(book)
        cases.append(case)
    return cases


def wait_for_calls(state, count):
    deadline = time.monotonic() + 15
    while state['calls'] < count and time.monotonic() < deadline:
        time.sleep(.02)
    assert state['calls'] == count, state


def install(app, first):
    # Exercise actual generators through the first model boundary. Never create an SDK client.
    state = {'calls': 0, 'posts': [], 'first': first}
    mutex = threading.Lock()

    def blocked(*args, **kwargs):
        with mutex:
            state['calls'] += 1
        threading.Event().wait(180)
        raise TimeoutError('Test was supposed to stop while waiting for the model')

    LLMClient.__init__ = lambda self, *args, **kwargs: None
    LLMClient.chat = blocked

    @app.before_request
    def trace_generation():
        if request.method == 'POST' and request.path.startswith('/api/novel/'):
            state['posts'].append(request.path)

    client = app.test_client()
    manifest = Path(os.environ['FATELOOM_DATA_DIR']) / 'interruptions.json'
    if first:
        cases = prepare(client)
        for index, case in enumerate(cases, 1):
            response = client.post(case['endpoint'], json={})
            assert response.status_code == 200, response.status_code
            case['task'] = response.get_json()['data']['task_id']
            wait_for_calls(state, index)
            task = TaskManager().get_task(case['task'])
            assert task.status.value == 'processing'
            if case['stage'] == 'characters':
                assert task.progress == 50
        manifest.write_text(json.dumps(cases), encoding='utf-8')
    else:
        cases = json.loads(manifest.read_text(encoding='utf-8'))
    state['cases'] = cases
    return state


def verify_restart(client, state):
    def get(path):
        response = client.get(path)
        assert response.status_code == 200, path
        return response.get_json()['data']

    chapter_case = next(case for case in state['cases'] if case['stage'] == 'chapter')
    path = '/api/novel/chapter/' + chapter_case['chapter']
    for case in state['cases']:
        book = get('/api/novel/project/' + case['project'])
        assert book['characters'] == CARDS and book['narrative_config'] == CONFIG
        stage = case['stage']
        if stage in STAGES:
            assert book['task_failure'] == {'stage': stage, 'reason': 'interrupted'}
            assert book.get(STAGES[stage][1]) is None
        else:
            chapter = get(path)
            assert chapter['generation_failure'] == 'interrupted' and not chapter['generation_task_id']
            assert chapter['draft_text'] == ORIGINAL and chapter['progress'] == 0
            assert chapter['narrative_state_update'] == NARRATIVE
            assert get(case['draft'])['draft_text'] == DRAFT
            assert get(path + '/versions')['versions'][0]['draft_preview'] == ORIGINAL
        task = get('/api/graph/task/' + case['task'])
        assert task['status'] == 'failed' and task['progress'] == 0 and not task['progress_detail'], stage
    assert state['calls'] == 0 and not state['posts']
    for index, case in enumerate(state['cases'], 1):
        response = client.post(case['endpoint'], json={})
        assert response.status_code == 200
        assert response.get_json()['data']['task_id'] != case['task']
        wait_for_calls(state, index)
    assert state['posts'] == [case['endpoint'] for case in state['cases']]
    assert get(path)['draft_text'] == ORIGINAL
    assert get(path)['narrative_state_update'] == NARRATIVE
    assert get(chapter_case['draft'])['draft_text'] == DRAFT
