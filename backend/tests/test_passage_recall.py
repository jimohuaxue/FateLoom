"""Offline checks at the actual chapter model boundary."""
from types import SimpleNamespace

import pytest

from app.services import chapter_agent as editor


BOOK = 'novel_recall'


def saved(number, text, **fields):
    return {'project_id': BOOK, 'chapter_number': number, 'draft_text': text, **fields}


@pytest.fixture
def capture(monkeypatch):
    prompts = []
    reads = []

    def send(messages, **kwargs):
        prompts.append('\n'.join(message['content'] for message in messages))
        return {}

    monkeypatch.setattr(editor, 'LLMClient', lambda **kw: SimpleNamespace(chat_json=send, chat=send))
    monkeypatch.setattr(editor, 'ZepToolsService', lambda: None)
    monkeypatch.setattr(editor.NovelProjectManager, 'get_project', lambda pid: {
        'project_id': pid, 'characters': [{'name': '江秋'}],
        'narrative_state': {'reader_known_facts': ['结局泄露']},
    })
    monkeypatch.setattr(editor.continuity, 'context_for_chapter',
                        lambda pid, number, character=None: '角色记忆' if character else '作者确认的事实')

    def build(chapters, request):
        def load(pid):
            reads.append(pid)
            return iter(chapters)
        monkeypatch.setattr(editor.ChapterManager, 'list_chapters', load)
        agent = editor.ChiefEditorAgent('', BOOK, request)
        return agent, prompts, reads

    return build


def test_old_chinese_clue_reaches_only_planning_and_drafting_once(capture):
    clue = '铜铃内壁刻着白鹿渡的潮汐暗号。'
    chapters = [saved(1, '半山的客栈刚关了门。\n\n' + clue, summary='夜宿山中')]
    chapters.extend(saved(i, '江秋坐在窗边，等雨停。\n' * 80) for i in range(2, 301))
    chapters.append(saved(302, '铜铃在结局泄露了秘密。', summary='未来章节'))
    request = {'chapter_number': 301, 'chapter_goal': ['江秋重返白鹿渡，解开铜铃暗号'],
               'appearing_characters': ['江秋'], 'recall_chars': 96, 'word_count': 800,
               'strict_full_chapter_generation': True}
    agent, prompts, reads = capture(chapters, request)
    agent._plan_chapter(301, request)
    agent._draft_chapter(301, {}, [], {}, request)
    agent._draft_chapter_chunked(301, {'scenes': [{}, {}]}, [], {}, request)
    assert len(prompts) == 4
    for prompt in prompts:
        assert prompt.count(clue) == 1
        assert '第1章' in prompt and '作者确认的事实' in prompt
        assert '结局泄露' not in prompt and '未来章节' not in prompt
        assert '半山的客栈' not in prompt and '夜宿山中' not in prompt
    agent._simulate_characters({}, request)
    agent._push_conflict({}, [], request)
    agent._check_knowledge_permissions({}, [], request)
    agent.chat('聊聊铜铃')
    agent.chat('聊聊铜铃', agent_type='character_江秋')
    assert len(prompts) == 9 and '角色记忆' in prompts[-1]
    assert all(clue not in prompt for prompt in prompts[4:])
    assert reads == [BOOK]


def test_only_earlier_saved_prose_in_the_same_book(capture):
    request = {'chapter_number': 12, 'chapter_requirement': 'Investigate the ORCHID cipher'}
    chapters = [
        {'project_id': BOOK, 'chapter_number': '1', 'draft': 'The Orchid cipher was written in salt.'},
        saved(2, 'Orchid cipher: foreign', project_id='elsewhere', summary='foreign summary'),
        saved(3, 'Orchid cipher: rolled back', narrative_state_writeback_status='rolled_back'),
        saved(4, 'Orchid cipher: busy', generation_task_id='running'),
        saved(5, 'Orchid cipher: generating', status='generating'),
        saved(6, 'Orchid cipher: planning', status='planning'),
        saved(7, '', draft='Orchid cipher: stale', section_draft='Orchid cipher: unsaved'),
        saved(8, '', summary='A summary of the Orchid cipher',
              chief_editor_output={'draft_text': 'Orchid cipher: intermediate'}),
        saved(9, 'orchidaceous decipherable', draft='Orchid cipher: replaced'),
        saved('oops', 'Orchid cipher: invalid'), saved(0, 'Orchid cipher: zero'),
        saved(12, 'Orchid cipher: current'), saved(13, 'Orchid cipher: future'),
    ]
    agent, prompts, _ = capture(chapters, request)
    agent._plan_chapter(12, request)
    text = prompts[0]
    assert 'The Orchid cipher was written in salt.' in text
    assert 'Orchid cipher:' not in text and 'foreign summary' not in text
    assert 'orchidaceous' not in text
    assert 'A summary of the Orchid cipher' in text  # Existing short-term progression is separate.
    assert 'A summary of the Orchid cipher' not in agent.passage_context


@pytest.mark.parametrize('limit', [0, -1, 1, 60, '120', 900, 999999, None, 'oops'])
def test_total_budget_includes_header_sources_and_separators(capture, limit):
    query = {'chapter_number': 80, 'foreshadowing_to_payoff': ['白鹿渡'], 'recall_chars': limit}
    rows = [saved(i, f'白鹿渡石桥第{i}孔藏着一封密信。' + '潮涨。' * 100) for i in range(1, 80)]
    agent, prompts, _ = capture(rows, query)
    agent._plan_chapter(80, query)
    block = agent.passage_context
    bound = 900 if limit in (None, 'oops') else max(0, min(2400, int(limit)))
    assert len(block) <= bound
    if bound < 50:
        assert not block and '密信' not in prompts[0]
    else:
        assert '第79章' in block and '白鹿渡' in block
        assert prompts[0].count(block) == 1


def test_match_near_end_of_unbroken_paragraph_survives_clipping(capture):
    request = {'chapter_number': 4, 'location': 'Moonspire', 'recall_chars': 100}
    body = 'rain ' * 15000 + 'Behind MOONSPIRE stood a painted door.'
    agent, prompts, _ = capture([saved(2, body), saved(3, body)], request)
    agent._plan_chapter(4, request)
    assert prompts[0].count('MOONSPIRE') == 1
    assert 'painted door' in prompts[0]
    assert len(agent.passage_context) <= 100


@pytest.mark.parametrize('number', [None, 'bad', 1, -1, True, 2.5])
def test_invalid_or_first_chapter_has_no_recall(capture, number):
    request = {'chapter_number': number, 'location': '白鹿渡'}
    agent, prompts, _ = capture([saved(1, '白鹿渡的潮汐暗号。', summary='未知时序的摘要')], request)
    assert not agent.passage_context
    agent._plan_chapter(1, request)
    assert '未知时序的摘要' not in prompts[0] and '结局泄露' not in prompts[0]


def test_future_summary_cannot_expose_live_state(capture):
    request = {'chapter_number': 2, 'location': '白鹿渡'}
    chapters = [saved(1, '白鹿渡的潮汐暗号。', narrative_state_confirmed=True,
                      confirmed_narrative_state={'reader_known_facts': ['过去的事实']}),
                saved(3, '', summary='后文只存了摘要')]
    agent, prompts, _ = capture(chapters, request)
    agent._plan_chapter(2, request)
    assert '过去的事实' in prompts[0] and '结局泄露' not in prompts[0]


@pytest.mark.parametrize('book,number', [(BOOK, 2), ('another-book', 8)])
def test_generation_rejects_mismatched_target_before_using_context(capture, monkeypatch, book, number):
    agent, prompts, _ = capture([saved(5, '白鹿渡的绝密潮汐暗号。')], {'chapter_number': 8, 'location': '白鹿渡'})
    monkeypatch.setattr(editor.ChapterManager, 'get_chapter', lambda cid: saved(number, '', project_id=book))
    monkeypatch.setattr(agent, '_plan_chapter', lambda *args: pytest.fail('Wrong generation target'))
    with pytest.raises(ValueError):
        agent.generate_chapter('wrong-target')
    assert not prompts


def test_legacy_generation_uses_saved_request_and_target_before_reading_history(capture, monkeypatch):
    rows = [saved(1, '白鹿渡的铜铃藏在水底。'), saved(4, '白鹿渡的结局泄露。', summary='终章')]
    agent, prompts, reads = capture(rows, {})
    target = saved(2, '', chapter_request={'chapter_goal': '重回白鹿渡'})
    monkeypatch.setattr(editor.ChapterManager, 'get_chapter', lambda cid: target)

    class StopAfterPlanning(Exception):
        pass

    def stop(*args):
        raise StopAfterPlanning

    monkeypatch.setattr(agent, '_simulate_characters', stop)
    with pytest.raises(StopAfterPlanning):
        agent.generate_chapter('legacy')
    assert len(prompts) == 1 and '铜铃藏在水底' in prompts[0]
    assert '终章' not in prompts[0] and '结局泄露' not in prompts[0]
    assert reads == [BOOK]


def test_budget_only_changes_excerpt_in_model_prompts(capture):
    rows = [saved(1, '白鹿渡的潮汐暗号。' * 30)]
    for limit in [0, 100]:
        request = {'chapter_number': 2, 'location': '白鹿渡', 'recall_chars': limit,
                   'strict_full_chapter_generation': True}
        agent, prompts, _ = capture(rows, request)
        agent._plan_chapter(2, request)
        agent._draft_chapter(2, {}, [], {}, request)
        agent._draft_chapter_chunked(2, {}, [], {}, request)
        assert request['recall_chars'] == limit
    for off, on in zip(prompts[:3], prompts[3:], strict=True):
        assert 'recall_chars' not in off
        assert on.replace(agent.passage_context, '') == off
        assert len(on) - len(off) <= 100


def test_blank_or_unrelated_requests_do_not_dump_prose(capture):
    for fields in ({'chapter_plan': {'chapter_goal': 'Orchid'}}, {'location': 'Harbor'},
                   {'chapter_goal': ['the and it']}, {'chapter_goal': [None, {'note': 'orchid'}]}):
        agent, _, _ = capture([saved(1, 'The Orchid cipher and its key.')], {'chapter_number': 2, **fields})
        assert not agent.passage_context
