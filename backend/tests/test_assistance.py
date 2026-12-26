"""Offline rewrite requests never apply prose or rewrite the recovery draft."""
import json
from types import SimpleNamespace

import pytest
from flask import Flask

from app.api import novel_bp
from app.models import ChapterManager as C, NovelProjectManager as P
from app.utils.llm_client import LLMClient


@pytest.fixture
def work(tmp_path, monkeypatch):
    from app import writing_store
    monkeypatch.setattr(writing_store, 'current', None)
    monkeypatch.setattr(P, 'NOVEL_PROJECTS_DIR', str(tmp_path / 'novel_projects'))
    monkeypatch.setattr(C, 'CHAPTERS_DIR', str(tmp_path / 'novel_chapters'))
    app = Flask(__name__)
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    pid = P.create_project('灯船')['project_id']
    chapter = C.create_chapter(pid, 1)
    chapter['draft_text'] = '不外发🌊 雨落。\r\n  灯亮。尾声保密'
    C.save_chapter(chapter)
    args = dict(project_id=pid, base_updated_at=chapter['updated_at'], draft_saved_at=None,
                start=5, selection='雨落。\r\n  灯亮。', instruction='更生动')
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        body = json.dumps({'paragraphs':['雨落无声。','河灯亮了。']}, ensure_ascii=False)
        return SimpleNamespace(usage={'prompt_tokens':76,'completion_tokens':28},
                               choices=[SimpleNamespace(message=SimpleNamespace(content=body))])
    def client(self, **kwargs):
        self.model = 'offline'
        self.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(LLMClient, '__init__', client)
    return app.test_client(), chapter, args, calls


def test_rewrite_sends_only_selection_and_cannot_publish_it(work):
    api, chapter, payload, calls = work
    route = '/api/novel/chapter/' + chapter['chapter_id']
    res = api.post(route+'/rewrite',json=payload)
    assert res.status_code == 200
    assert res.json['data']['paragraphs'] == ['雨落无声。','河灯亮了。']
    assert len(calls) == 1
    prompt = str(calls[0]['messages'])
    assert '雨落。' in prompt and '更生动' in prompt
    assert '不外发' not in prompt and '尾声保密' not in prompt
    assert C.get_chapter(chapter['chapter_id']) == chapter
    assert api.get(route+'/draft').json['data'] is None
    assert api.get(route+'/versions').json['data']['count'] == 0
    row, = api.get(route+'/usage').json['data']['rows']
    assert (row['operation'],row['stage'],row['input']) == ('rewrite','writing',76)
    for fmt in ('txt','md'):
        exported = api.get('/api/novel/project/' + payload['project_id']+'/manuscript?format='+fmt)
        assert '雨落。' in exported.text and '河灯亮了。' not in exported.text


@pytest.mark.parametrize('change', [dict(start=1),dict(base_updated_at='stale'),dict(project_id='other'),
    dict(draft_saved_at='unknown'),dict(selection='改过的内容'),dict(selection='')])
def test_mismatch_does_not_start_a_paid_request(work, change):
    api, chapter, payload, calls = work
    r = api.post('/api/novel/chapter/'+chapter['chapter_id']+'/rewrite',json={**payload,**change})
    assert r.status_code in (400,409) and not calls


def test_inflight_change_preserves_the_other_edit_and_refuses_the_preview(work, monkeypatch):
    api, chapter, payload, calls = work
    route = '/api/novel/chapter/'+chapter['chapter_id']
    draft = dict(base_updated_at=chapter['updated_at'], draft_text='潮落。灯灭。', title='', summary='')
    stamp = api.put(route+'/draft',json=draft).json['data']['saved_at']
    payload.update(draft_saved_at=stamp, start=0,selection='潮落。')
    def complete(*args, **kw):
        assert api.put(route+'/draft',json={**draft,'saved_at':stamp,'draft_text':'不替换我的新句子'}).status_code == 200
        return {'paragraphs':['潮声渐弱。']}
    monkeypatch.setattr(LLMClient, 'chat_json', complete)
    assert api.post(route+'/rewrite',json=payload).status_code == 409
    assert api.get(route+'/draft').json['data']['draft_text'] == '不替换我的新句子'
    assert C.get_chapter(chapter['chapter_id']) == chapter


@pytest.mark.parametrize('response',[{},[],{'paragraphs':['一段']},{'paragraphs':['第一段','  ']},
                                      {'paragraphs':['一\n二','三']},{'paragraphs':['一',3]}])
def test_invalid_proposal_is_not_returned(work, monkeypatch, response):
    api, chapter, payload, calls = work
    monkeypatch.setattr(LLMClient, 'chat_json',lambda *a,**k: response)
    assert api.post('/api/novel/chapter/'+chapter['chapter_id']+'/rewrite',json=payload).status_code == 502


def test_rewrite_does_not_resubmit_after_lost_response(monkeypatch, tmp_path):
    from app.utils import llm_client
    options = []
    monkeypatch.setattr(llm_client, 'OpenAI', lambda **kw: options.append(kw))
    LLMClient(api_key='offline', max_retries=0)
    assert options[0]['max_retries'] == 0


@pytest.mark.parametrize('bad_update', [None, ['错误的更新'], '状态缺失', {'character_states': ['阿舟']}])
def test_truncated_review_retains_real_draft_and_never_claims_success(work, monkeypatch, bad_update):
    from app.services import chapter_agent
    from app.api import novel
    from app.models import TaskManager
    from app.config import Config
    api, chapter, payload, calls = work
    monkeypatch.setattr(TaskManager,'TASKS_DIR',str(C._get_chapter_dir(chapter['chapter_id']) + '/test_tasks'))
    monkeypatch.setattr(TaskManager,'_instance',None)
    monkeypatch.setattr(novel,'threading',SimpleNamespace(Thread=lambda **kw: SimpleNamespace(start=kw['target'])))
    monkeypatch.setattr(Config,'LLM_STREAM_OUTPUT',False)
    monkeypatch.setattr(chapter_agent,'ZepToolsService',lambda:None)
    book = P.get_project(payload['project_id'])
    book['narrative_config'] = {'tone':'quiet'}
    P.save_project(book)
    def create(**options):
        role = options['messages'][0]['content']
        body = json.dumps({'draft_text':'有人敲响了小镇的铜钟。', 'title':'潮声',
                           'narrative_state_update':bad_update}, ensure_ascii=False)
        if '时间线检查专家' in role and bad_update is None:
            body = '{"timeline_risks":['
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=body))])
    original = LLMClient.__init__
    def configure(self, **kwargs):
        original(self, **kwargs)
        self.client.chat.completions.create = create
    monkeypatch.setattr(LLMClient, '__init__',configure)
    res = api.post('/api/novel/chapter/generate',json={'project_id':payload['project_id'],'chapter_number':2})
    assert res.status_code == 200
    generated = C.get_chapter(res.json['data']['chapter_id'])
    assert generated['draft_text'] == '有人敲响了小镇的铜钟。'
    assert generated['status'] == 'completed' and not generated['generation_task_id']
    assert generated['timeline_check']['status'] == 'incomplete'
    assert generated['timeline_check']['passed'] is False
    assert 'timeline_check' in generated['incomplete_steps']
    assert generated['foreshadowing_check'] and not generated['narrative_state_confirmed']
    if bad_update is not None:
        assert generated['narrative_state_update'] is None
        assert 'narrative_state_update' in generated['incomplete_steps']
        assert api.post('/api/novel/chapter/'+generated['chapter_id']+'/confirm-state',json={}).status_code == 400
        assert '有人敲响了小镇的铜钟。' in api.get('/api/novel/project/'+payload['project_id']+'/manuscript').text


def test_unusable_postprocessing_does_not_replace_the_manuscript_or_imply_success(work, monkeypatch):
    from app.services import chapter_agent
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda: None)
    agent = chapter_agent.ChiefEditorAgent('', work[1]['project_id'], {'chapter_number': 1, 'word_count': 500})
    prose = '江秋在渡口等船。' * 120
    def respond(self, messages, **kwargs):
        role = messages[0]['content']
        if '文风润色' in role:
            return {'polished_draft_text': [prose] * 4, 'applied': True}
        if '长度统筹' in role:
            return {'adjusted_draft_text': ['未采纳的内容' * 120], 'applied': True}
        return {'draft_text': prose, 'title': '渡口'} if '主笔' in role or '总编' in role else {}
    monkeypatch.setattr(LLMClient, 'chat_json', respond)
    monkeypatch.setattr(agent, '_draft_chapter', lambda **kwargs: {'draft_text': prose})
    result = agent.generate_chapter(work[1]['chapter_id'])
    assert result['draft_text'] == prose
    for step in ('style_polish','length_adjustment','character_arc_check','reader_experience_check','author_preference_learning'):
        assert step in result['incomplete_steps']
        assert result[step]['status'] == 'incomplete'
    assert '未完成' in C.format_chapter_markdown(result)


def test_reasoning_override_is_opt_in_and_scoped_to_deepseek(work, monkeypatch):
    from app.config import Config
    llm = LLMClient()
    api, chapter, payload, calls = work
    llm.model = 'DeepSeek-V4.1-Flash'
    llm.chat([],stream=False)
    assert 'extra_body' not in calls[-1]
    monkeypatch.setattr(Config, 'LLM_DISABLE_THINKING', True, raising=False)
    llm.chat([],stream=False)
    assert calls[-1]['extra_body']=={'thinking':{'type':'disabled'}}
    llm.model = 'unrelated'
    llm.chat([],stream=False)
    assert 'extra_body' not in calls[-1]


@pytest.mark.parametrize('stream', [True, False])
def test_length_limit_reports_truncation_and_keeps_charge(work, monkeypatch, stream):
    from app import chapter_usage
    api, chapter, args, _ = work
    cid = chapter['chapter_id']
    client = LLMClient()
    def create(**options):
        choice = SimpleNamespace(finish_reason='length', message=SimpleNamespace(content='{"part":'),
                                 delta=SimpleNamespace(content='{"part":'))
        totals = SimpleNamespace(prompt_tokens=310, completion_tokens=7800)
        if stream:
            return iter([SimpleNamespace(choices=[choice]), SimpleNamespace(choices=[],usage=totals)])
        return SimpleNamespace(choices=[choice],usage=totals)
    client.client.chat.completions.create = create
    with chapter_usage.track(args['project_id'],cid,'generate'),chapter_usage.stage('review'):
        with pytest.raises(ValueError, match='上限'):
            client.chat_json([],stream=stream)
    row,=chapter_usage.records(cid)
    assert row['status']=='truncated' and row['output']==7800


@pytest.mark.parametrize('envelope', [True,False])
def test_character_agents_use_json_objects_without_losing_arrays(work, monkeypatch, envelope):
    from app.services import chapter_agent, narrative_config_generator as configs
    api, chapter, args, calls = work
    entry = {'character_name':'江秋','actions':['开门']}
    def respond(messages, **kw):
        assert '"characters"' in messages[-1]['content']
        return {'characters':[entry]} if envelope else [entry]
    monkeypatch.setattr(chapter_agent,'ZepToolsService',lambda:None)
    monkeypatch.setattr(LLMClient,'chat_json',lambda self,*a,**k:respond(*a,**k))
    author = chapter_agent.ChiefEditorAgent('', args['project_id'], {'chapter_number':1})
    author.characters=[{'name':'江秋'}]
    assert author._simulate_characters({}, {}) == [entry]
    narrator = configs.NarrativeConfigGenerator(project_id=args['project_id'])
    assert narrator._generate_characters_config(author.characters,{}, {}) == [entry]


def test_an_overlapping_rewrite_in_the_same_worker_is_not_billed_twice(work, monkeypatch):
    api, chapter, payload, calls = work
    route = '/api/novel/chapter/'+chapter['chapter_id']+'/rewrite'
    duplicate = []
    def answer(*a,**kw):
        if not duplicate:
            duplicate.append(True)
            duplicate.append(api.post(route,json=payload).status_code)
        return {'paragraphs':['冷雨。','灯起。']}
    monkeypatch.setattr(LLMClient,'chat_json',answer)
    assert api.post(route,json=payload).status_code == 200
    assert duplicate == [True,409]
    assert api.post(route,json=payload).status_code == 200


def test_malformed_nested_draft_never_becomes_failure_text(work,monkeypatch):
    from app.services import chapter_agent
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda:None)
    monkeypatch.setattr(LLMClient,'chat_json',lambda *args, **kwargs:'invalid JSON')
    author = chapter_agent.ChiefEditorAgent('',work[1]['project_id'],{'chapter_number':1})
    with pytest.raises(ValueError):
        author._draft_chapter(1,{},[],{},{})


@pytest.mark.parametrize('data', ['{', [], 42, None])
def test_malformed_secondary_check_cannot_become_a_low_risk_pass(work,monkeypatch,data):
    from app.services import chapter_agent
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda:None)
    monkeypatch.setattr(LLMClient,'chat_json',lambda *args, **kwargs:data)
    author = chapter_agent.ChiefEditorAgent('',work[1]['project_id'],{'chapter_number':1})
    with pytest.raises(ValueError):
        author._check_timeline({'draft_text':'潮声'})


def test_short_chapter_target_is_not_silently_raised_or_made_worse(work,monkeypatch):
    from app.services import chapter_agent
    monkeypatch.setattr(chapter_agent,'ZepToolsService',lambda:None)
    author = chapter_agent.ChiefEditorAgent('',work[1]['project_id'],{'chapter_number':1})
    assert author._target_chapter_word_count({'word_count':500}) == 500
    assert author._target_chapter_word_count({'word_count':3000}) == 3000
    monkeypatch.setattr(LLMClient,'chat_json',lambda *a,**kw:{'applied':True,'adjusted_draft_text':'改'*1700})
    original = '雨'*950
    adjustment=author._adjust_chapter_length({'draft_text':original},{'word_count':500})
    assert adjustment['target_range'][0] <= 500 <= adjustment['target_range'][1]
    assert not adjustment['applied'] and adjustment['adjusted_draft_text']==original


def test_planning_obeys_target_and_does_not_request_an_entire_draft(work,monkeypatch):
    from app.services import chapter_agent
    monkeypatch.setattr(chapter_agent,'ZepToolsService',lambda:None)
    captured=[]
    def chat(self,messages,**kwargs):
        captured.append(messages[-1]['content'])
        return {'chapter_title':'雾','expected_word_count':3000,'scenes':[]}
    monkeypatch.setattr(LLMClient,'chat_json',chat)
    author=chapter_agent.ChiefEditorAgent('',work[1]['project_id'],{'chapter_number':2})
    request={'chapter_number':2,'word_count':900,'chapter_goal':['找钟'],
             'narrative_config':{'pacing':{'target_word_count':3000}}}
    plan=author._plan_chapter(2,request)
    assert '正文草案（完整故事文本）' not in captured[0]
    assert '3000' not in captured[0] and '"expected_word_count": 900' in captured[0]
    assert plan['expected_word_count']==900
    assert request['narrative_config']['pacing']['target_word_count']==3000
