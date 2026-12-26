"""Assert the actual agent prompt boundary without a paid model."""
from types import SimpleNamespace

from app.models import NovelProjectManager as Books, ChapterManager as Chapters
from app.services import chapter_agent, continuity


def test_memory_context_obeys_order_and_character_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(Books, 'NOVEL_PROJECTS_DIR', str(tmp_path / 'novel_projects'))
    monkeypatch.setattr(Chapters, 'CHAPTERS_DIR', str(tmp_path / 'novel_chapters'))
    book = Books.create_project('渡口')
    pid = book['project_id']
    book.update(characters=[{'name':'江秋','personality':'好奇','secret':'全局身份剧透'},
                            {'name':'钟匠','secret':'另一角色的秘密'}],
                outline={'ending':'大纲结局'}, narrative_state={'reader_known_facts':['未来的钥匙']})
    Books.save_project(book)
    first = Chapters.create_chapter(pid, 1)
    first.update(draft_text='江秋见到青鸟。', summary='前章', narrative_state_confirmed=True,
                 confirmed_narrative_state={'reader_known_facts':['先前的线索']})
    Chapters.save_chapter(first)
    later = Chapters.create_chapter(pid, 4)
    later.update(draft_text='未来的钥匙。', summary='后章', narrative_state_confirmed=True)
    Chapters.save_chapter(later)
    seen = []
    def lookup(project, number, character=None):
        assert pid == project and number == 2
        return '青鸟是化名' if character == '江秋' else '作者确认的设定'
    monkeypatch.setattr(continuity, 'context_for_chapter', lookup)
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda: None)
    monkeypatch.setattr(chapter_agent, 'LLMClient', lambda **kw: SimpleNamespace(
        chat_json=lambda messages, **kw: seen.append(str(messages)) or {},
        chat=lambda messages, **kw: seen.append(str(messages)) or '明白'))
    agent = chapter_agent.ChiefEditorAgent('',pid,{'chapter_number': 2})
    agent._plan_chapter(2,{})
    agent._draft_chapter(2,{},[],{},{'word_count':800})
    agent._check_knowledge_permissions({},[],{})
    assert len(seen) == 3
    assert all('作者确认的设定' in prompt for prompt in seen)
    assert all('未来的钥匙' not in prompt and '后章' not in prompt for prompt in seen)
    assert '先前的线索' in seen[0]
    agent.chat('见过谁？',agent_type='character_江秋')
    assert '青鸟是化名' in seen[-1] and '好奇' in seen[-1]
    for spoiler in ('另一角色的秘密','作者确认的设定','未来的钥匙','大纲结局','全局身份剧透'):
        assert spoiler not in seen[-1]
