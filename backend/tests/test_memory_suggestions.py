"""Exercise real routes, saved books, JSON parsing and metering with an offline provider."""
import json
from types import SimpleNamespace

import pytest

from app import chapter_usage, writing_store as store
from app.api.novel.recovery import draft_path
from app.config import Config
from app.models import ChapterManager as C, NovelProjectManager as P
from app.utils.llm_client import LLMClient
from test_continuity import book, save  # noqa: F401


KNOWLEDGE = dict(character='江秋', kind='knowledge', topic='住处', value='南岸', quote='落脚南岸')
CLUE = dict(character='江秋', kind='foreshadowing', topic='失针', value='钟上缺针',
            stage='planted', quote='钟上少了一根针。')


@pytest.fixture
def source(book, monkeypatch):
    chapter = book.chapters[0]
    book.cid = chapter['chapter_id']
    book.body = dict(chapter_id=book.cid, source_revision=chapter['updated_at'])
    book.suggest = lambda: book.client.post(book.url + '/suggest', json=book.body)
    book.calls = []
    book.output = {'suggestions': [KNOWLEDGE, CLUE]}
    book.during = lambda: None

    def create(**kwargs):
        book.calls.append(kwargs)
        book.during()
        content = json.dumps(book.output, ensure_ascii=False)
        return SimpleNamespace(usage={'prompt_tokens': 30, 'completion_tokens': 45},
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    def init(llm, **options):
        assert options == {'max_retries': 0}
        llm.model = 'offline'
        llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    monkeypatch.setattr(LLMClient, '__init__', init)
    monkeypatch.setattr(Config, 'LLM_STREAM_OUTPUT', True)
    return book


def test_extract_is_explicit_metered_and_not_adopted_until_review(source):
    b = source
    before = P.get_project(b.pid)
    assert b.client.get(b.url).json['data']['entries'] == [] and not b.calls
    response = b.suggest()
    assert response.status_code == 200 and response.json['success']
    first, second = response.json['data']['suggestions']
    assert first == {**KNOWLEDGE, **b.body}
    assert second == {**CLUE, **b.body}
    call, = b.calls
    assert not call.get('stream') and 0 < call['max_tokens'] <= 4096
    assert call['messages'][-1] == {'role': 'user', 'content': b.chapters[0]['draft_text']}
    assert '铜钥匙' not in str(call)
    row, = chapter_usage.records(b.cid)
    assert (row['operation'], row['stage'], row['output']) == ('extract', 'review', 45)
    assert '江秋' not in str(row)
    assert P.get_project(b.pid) == before and C.get_chapter(b.cid) == b.chapters[0]
    assert b.client.get(b.url).json['data'] == {'version': 0, 'entries': []}
    assert not b.context(2)
    save(b, 0, first)
    assert '南岸' in b.context(2) and '缺针' not in b.context(2)
    assert b.suggest().json['data']['suggestions'] == [second]
    assert len(b.calls) == 2


def test_reject_unsafe_sources_before_call(source):
    b = source
    for update, status in [({'chapter_id':'../x'},400), ({'source_revision':'old'},409),
                           ({'text':'client prose'},400), ({'chapter_id':True},400)]:
        assert b.client.post(b.url + '/suggest', json={**b.body, **update}).status_code == status
    other = P.create_project('外书')['project_id']
    assert b.client.post(b.url.replace(b.pid, other) + '/suggest', json=b.body).status_code == 404
    for update, status in [({'generation_task_id':'task'},409), ({'status':'generating'},409),
                           ({'narrative_state_writeback_status':'rolled_back'},409),
                           ({'draft_text':' '},400), ({'draft_text':'长'*12001},413)]:
        chapter = {**b.chapters[0], **update}
        C.save_chapter(chapter)
        b.body['source_revision'] = chapter['updated_at']
        assert b.suggest().status_code == status
    assert not b.calls


@pytest.mark.parametrize('change,status', [('draft',409), ('revision',409), ('owner',404), ('busy',409)])
def test_recheck_after_call(source, change, status, monkeypatch):
    b = source
    def mutate():
        assert not store.current or not getattr(store.current.local, 'conn', None)
        if change == 'draft':
            store.atomic_write_json(draft_path(b.cid), {'text':'草稿'})
        elif change == 'owner':
            # SQL prevents reassignment on write. Simulate a bad read at the manager boundary.
            monkeypatch.setattr(C, 'get_chapter', lambda cid: {**b.chapters[0], 'project_id':'foreign'})
        else:
            fields = {'revision':{}, 'busy':{'generation_task_id':'task'}}
            C.save_chapter({**b.chapters[0], **fields[change]})
    b.during = mutate
    response = b.suggest()
    assert response.status_code == status and 'data' not in response.json
    assert len(b.calls) == 1
    if change == 'draft':
        assert b.suggest().status_code == 409 and len(b.calls) == 1


def test_strict_evidence_and_limits(source):
    b = source
    items = [None, 4, {}, *[dict(KNOWLEDGE, **fields) for fields in [
        {'chapter_id':'foreign'}, {'source_revision':'other'}, {'version':2}, {'status':'confirmed'},
        {'reveal_chapter':4}, {'quote':'落脚 南岸'}, {'character':'虚构'}, {'topic':True},
        {'value':'值'*301}, {'kind':'foreshadowing'}, {'stage':'developed'}, {'kind':'other'}]]]
    b.output = {'suggestions':items + [CLUE, CLUE, KNOWLEDGE, dict(KNOWLEDGE, quote='南岸')]}
    assert b.suggest().json['data']['suggestions'] == [{**i, **b.body} for i in [CLUE, KNOWLEDGE]]
    b.output = {'suggestions':[dict(KNOWLEDGE, topic=str(i)) for i in range(100)]}
    assert len(b.suggest().json['data']['suggestions']) == 8


def test_no_error_leak_or_resubmit(source, caplog, monkeypatch):
    calls = []
    def fail(*args, **kwargs):
        calls.append(1)
        raise ValueError('私密模型内容')
    monkeypatch.setattr(LLMClient, 'chat_json', fail)
    result = source.suggest()
    assert result.status_code == 502 and calls == [1]
    assert '私密模型内容' not in caplog.text + str(result.json)


def test_concurrent_double_submit_is_rejected(source):
    replies = []
    def duplicate():
        source.during = lambda: None
        replies.append(source.suggest().status_code)
    source.during = duplicate
    assert source.suggest().status_code == 200
    assert replies == [409] and len(source.calls) == 1


@pytest.mark.parametrize('limit,expected', [(1100,1100),(8192,8192),(24000,12000)])
def test_deepseek_extraction_respects_smaller_limits_and_budgets_for_reasoning(source,monkeypatch,limit,expected):
    monkeypatch.setattr(Config,'LLM_MAX_TOKENS',limit)
    settings={'stages':{'review':{'model':'DeepSeek-V4.1-Flash'}}}
    assert source.client.put(f'/api/novel/project/{source.pid}/pricing',json=settings).status_code==200
    assert source.suggest().status_code==200
    call,=source.calls
    assert call['max_tokens']==expected
