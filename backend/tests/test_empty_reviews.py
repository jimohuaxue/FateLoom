"""Offline checks for missing or invalid post-draft review results."""
from unittest.mock import Mock

import pytest

from app.services import chapter_agent


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(chapter_agent, 'LLMClient', Mock())
    monkeypatch.setattr(chapter_agent, 'ZepToolsService', lambda: None)
    monkeypatch.setattr(chapter_agent.NovelProjectManager, 'get_project', lambda pid: {})
    return chapter_agent.ChiefEditorAgent('', 'offline')


@pytest.mark.parametrize('response', [
    {}, '{}', {'passed': True}, {'risk_level': '低'},
    {'risk_level': '高', 'passed': 'false'}, {'risk_level': '中', 'passed': 1},
    {'risk_level': '', 'passed': True}, {'risk_level': '未知', 'passed': False},
    {'risk_level': '低', 'passed': True, 'status': 'incomplete'},
])
def test_character_arc_requires_risk_and_boolean_verdict(agent, response):
    agent.llm.chat_json.return_value = response
    with pytest.raises(ValueError):
        agent._check_character_arc({'draft_text': '灯灭了。'})


@pytest.mark.parametrize('risk, passed', [('高', False), ('低', True)])
def test_character_arc_keeps_model_verdict_and_evidence(agent, risk, passed):
    risks = [] if passed else [{'description': '动机突变'}]
    agent.llm.chat_json.return_value = {
        'risk_level': risk, 'passed': passed, 'ooc_risks': risks, 'overall_assessment': '证据见正文',
    }
    report = agent._check_character_arc({'draft_text': '灯灭了。'})
    assert report['risk_level'] == risk
    assert report['passed'] is passed
    assert report['ooc_risks'] == risks
    assert report['summary'] == '证据见正文'


READER_REPORT = {
    'risk_level': '中', 'hook_score': 0, 'tension_score': 4, 'clarity_score': 9, 'payoff_score': 10,
}


@pytest.mark.parametrize('missing', READER_REPORT.keys())
def test_reader_experience_requires_risk_and_all_four_scores(agent, missing):
    response = READER_REPORT.copy()
    del response[missing]
    agent.llm.chat_json.return_value = response
    with pytest.raises(ValueError):
        agent._evaluate_reader_experience({'draft_text': '灯灭了。'})


@pytest.mark.parametrize('response', [
    {}, '{}', {'summary': '读感尚可'}, {**READER_REPORT, 'status': 'incomplete'},
    {**READER_REPORT, 'risk_level': '未知'}, {**READER_REPORT, 'risk_level': []},
])
def test_reader_experience_rejects_empty_or_invalid_reports(agent, response):
    agent.llm.chat_json.return_value = response
    with pytest.raises(ValueError):
        agent._evaluate_reader_experience({'draft_text': '灯灭了。'})


@pytest.mark.parametrize('score', [None, True, [], '', '差', -1, '11', 4.5, float('inf')])
def test_reader_experience_rejects_invalid_scores(agent, score):
    agent.llm.chat_json.return_value = {**READER_REPORT, 'clarity_score': score}
    with pytest.raises(ValueError):
        agent._evaluate_reader_experience({'draft_text': '灯灭了。'})


def test_reader_experience_keeps_scores_and_feedback(agent):
    agent.llm.chat_json.return_value = {
        **READER_REPORT, 'tension_score': '4', 'payoff_score': '10', 'suggestions': ['补充线索'],
    }
    report = agent._evaluate_reader_experience({'draft_text': '灯灭了。'})
    assert {key: report[key] for key in READER_REPORT} == READER_REPORT
    assert report['suggestions'] == ['补充线索']