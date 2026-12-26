"""Chapter usage accounting with disposable libraries and an offline provider."""
from types import SimpleNamespace

import pytest
from flask import Flask

from app.api import novel_bp
from app.config import Config
from app.models import ChapterManager as C, NovelProjectManager as P, TaskManager
from app.utils.llm_client import LLMClient


@pytest.fixture
def book(tmp_path, monkeypatch):
    monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(tmp_path / 'novel_projects'))
    monkeypatch.setattr(C, 'CHAPTERS_DIR', str(tmp_path / 'novel_chapters'))
    monkeypatch.setattr(TaskManager, 'TASKS_DIR', str(tmp_path / 'task_states'))
    monkeypatch.setattr(TaskManager, '_instance', None)
    monkeypatch.setattr(Config, 'LLM_MODEL_NAME', 'project-fallback')
    app = Flask(__name__)
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    pid = P.create_project('渡口')['project_id']
    chapter = C.create_chapter(pid, 1)
    return app.test_client(), pid, chapter['chapter_id']


def test_author_sets_models_and_prices_without_changing_global_settings(book):
    client, pid, cid = book
    endpoint = f'/api/novel/project/{pid}/pricing'
    result = client.get(endpoint)
    assert result.status_code == 200
    before = result.get_json()['data']
    assert before['default_model'] == 'project-fallback'
    assert not before['stages'] and before['budget'] is None
    policy = {'currency': 'CNY', 'budget': '0.20', 'default_model': 'economy',
              'stages': {'writing': {'model':'writer', 'input':'1.2', 'output':'8.5'}}}
    assert client.put(endpoint, json=policy).status_code == 200
    saved = client.get(endpoint).get_json()['data']
    assert saved['stages'] == policy['stages'] and saved['default_model'] == 'economy'
    assert Config.LLM_MODEL_NAME == 'project-fallback'
    for bad in ({'currency':'other'}, {'budget':-1}, {'budget':'NaN'}, {'budget': True},
                {'stages':{'arbitrary':{}}}, {'stages':{'review':{'output':'123e666'}}},
                {'stages':{'review':{'api_key':'unwanted'}}}, {'default_model': 'a\nb'}):
        assert client.put(endpoint, json=bad).status_code == 400
        assert client.get(endpoint).get_json()['data'] == saved
    assert client.get('/api/novel/project/not-here/pricing').status_code == 404
    assert client.get(f'/api/novel/chapter/{cid}/usage').get_json()['data']['calls'] == 0


def offline_client(create):
    client = object.__new__(LLMClient)
    client.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    client.model = 'global'
    return client


def test_stream_and_non_stream_costs_share_no_text_or_credentials(book):
    from app import chapter_usage as meter
    client, pid, cid = book
    pricing = f'/api/novel/project/{pid}/pricing'
    ledger = f'/api/novel/chapter/{cid}/usage'
    rates = {'model':'editor', 'input':'1.5', 'output':'8'}
    policy = {'currency':'CNY', 'budget':'0.003', 'stream_usage':True,
              'stages':{'writing':rates, 'review':rates}}
    assert client.put(pricing, json=policy).status_code == 200
    requests = []
    def provider(**kwargs):
        requests.append(kwargs)
        info = SimpleNamespace(prompt_tokens=1000, completion_tokens=250)
        if kwargs.get('stream'):
            return iter([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='样稿'))]),
                         SimpleNamespace(choices=[], usage=info)])
        return SimpleNamespace(usage=info, choices=[SimpleNamespace(message=SimpleNamespace(content='样稿'))])
    llm = offline_client(provider)
    with meter.track(pid, cid, 'generate'):
        with meter.stage('writing'):
            assert llm.chat([{'content':'私密原文'}], stream=True) == '样稿'
        with meter.stage('review'):
            assert llm.chat([], stream=False) == '样稿'
    llm.chat([], stream=True)
    assert [r['model'] for r in requests] == ['editor', 'editor', 'global']
    assert requests[0]['stream_options'] == {'include_usage':True}
    assert all('stream_options' not in r for r in requests[1:])
    result = client.get(ledger).get_json()['data']
    assert result['calls'] == 2 and result['input'] == 2000 and result['output'] == 500
    assert result['totals'] == {'CNY':'0.007'} and result['over_budget']
    assert {r['stage'] for r in result['rows']} == {'writing','review'}
    assert all(r['cost'] == '0.0035' for r in result['rows'])
    assert result['unknown'] == 0
    assert client.put(pricing, json={'currency':'USD', 'budget':'5'}).status_code == 200
    after = client.get(ledger).get_json()['data']
    assert after['rows'] == result['rows'] and after['totals'] == result['totals']
    assert not after['over_budget']
    saved = meter.ledger_path(cid).read_text()
    assert all(private not in saved for private in ['私密原文','样稿','messages','api_key'])


def test_generation_retry_chat_and_simulation_bill_only_their_chapter(book, monkeypatch):
    from app.api import novel
    from app.services import chapter_agent
    from app import chapter_usage as meter
    client, pid, cid = book
    project = P.get_project(pid)
    project.update(narrative_config={'tone':'calm'}, graph_id='fixture-graph', characters=[{'name':'阿岚'}])
    P.save_project(project)
    monkeypatch.setattr(Config, 'LLM_STREAM_OUTPUT', False)
    monkeypatch.setattr(novel, 'threading', SimpleNamespace(
        Thread=lambda **kw: SimpleNamespace(start=kw['target'])))
    models = []
    def create(**options):
        model = options['model']
        models.append(model)
        body = '{"draft_text":"渡船离开码头。", "title":"来信"}' if model == 'writing' else '{}'
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=body))],
                               usage={'prompt_tokens':101, 'completion_tokens':12})
    monkeypatch.setattr(chapter_agent, 'LLMClient', lambda **kw: offline_client(create))
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda: None)
    stages = {name:{'model':name} for name in meter.STAGES}
    assert client.put(f'/api/novel/project/{pid}/pricing', json={'stages':stages}).status_code == 200
    result = client.post('/api/novel/chapter/generate', json={
        'project_id':pid, 'chapter_number':2, 'chapter_request':{'strict_full_chapter_generation':True}})
    assert result.status_code == 200
    chapter = result.get_json()['data']['chapter_id']
    assert 'planning' in models
    assert C.get_chapter(chapter)['status'] == 'completed'
    base = '/api/novel/chapter/' + chapter
    assert client.post(base+'/regenerate', json={}).status_code == 200
    for endpoint in ('chapter/chat','simulate'):
        url = '/api/novel/'+endpoint
        data = {'project_id':pid, 'chapter_id':chapter, 'message':'继续', 'question':'假如'}
        assert client.post(url, json=data).status_code == 200
        assert client.post(url, json={**data, 'chapter_id': 'not-found'}).status_code == 404
    summary = client.get(base+'/usage').get_json()['data']
    assert set(models) == set(stages)
    assert summary['calls'] == len(models) and summary['unknown'] == len(models)
    assert summary['input'] == len(models)*101 and not summary['totals']
    assert {r['operation'] for r in summary['rows']} == {'generate','regenerate','chat','branch'}
    assert all(r['stage'] == r['model'] for r in summary['rows'])
    assert meter.records(cid) == []


def test_retry_after_timeout_is_distinct_and_missing_usage_is_not_zero(book, monkeypatch):
    from app import chapter_usage as meter
    from app.services import chapter_agent
    client, pid, cid = book
    monkeypatch.setattr(Config, 'LLM_STREAM_OUTPUT', False)
    seen = []

    def send(**opts):
        seen.append(opts['model'])
        if len(seen) == 1:
            raise TimeoutError('timed out')
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"scene_text":"雨停了。"}'))])

    monkeypatch.setattr(chapter_agent, 'LLMClient', lambda **kw: offline_client(send))
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda: None)
    client.put(f'/api/novel/project/{pid}/pricing', json={'default_model':'paper', 'stages':{
        'writing': {'input':'5', 'output':'6'}}})
    agent = chapter_agent.ChiefEditorAgent('', pid, {'chapter_number':1})
    with meter.track(pid, cid, 'regenerate'):
        result = agent._draft_chapter(1, {}, [], {}, {'word_count': 800})
    assert result['draft_text'] == '雨停了。'
    assert seen == ['paper', 'paper']
    summary = client.get(f'/api/novel/chapter/{cid}/usage').get_json()['data']
    assert [r['status'] for r in summary['rows']] == ['failed','returned']
    assert [r['retry'] for r in summary['rows']] == [False, True]
    assert summary['input'] is None and summary['output'] is None and summary['unknown'] == 2
    assert summary['totals'] == {}


def test_model_errors_cannot_echo_credentials_into_usage_logs_or_status(book, monkeypatch):
    from app.api import system
    from app import chapter_usage as usage
    import traceback
    import secrets
    client, pid, cid = book
    value = secrets.token_urlsafe(30)
    monkeypatch.setattr(Config, 'LLM_API_KEY', value)

    def failed(**options):
        raise TimeoutError('Timeout while using ' + value)

    monkeypatch.setattr(system, 'OpenAI', failed)
    assert value not in system._llm_status()['message']
    llm = offline_client(failed)
    llm.api_key = value
    with usage.track(pid, cid, 'chat'), usage.stage('chat'):
        try:
            llm.chat([], stream=True)
        except TimeoutError:
            assert value not in traceback.format_exc()
        else:
            pytest.fail('Provider timeout was not propagated')
    assert value not in client.get(f'/api/novel/chapter/{cid}/usage').get_data(as_text=True)
