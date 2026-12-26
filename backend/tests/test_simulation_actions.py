"""Offline contract for the optional social simulation runners."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


def test_deepseek_only_disables_strict_function_schema():
    from scripts.simulation_actions import prepare_actions
    original = {'type': 'function', 'function': {'name': 'create_post', 'strict': True,
                                                'parameters': {'additionalProperties': False}}}
    tool = Mock()
    tool.get_openai_tool_schema.return_value = original
    agent = SimpleNamespace(action_tools=[tool], perform_action_by_llm=AsyncMock(return_value=object()))
    graph = SimpleNamespace(get_agents=lambda: [(0, agent)])
    prepare_actions(graph, 'another-provider')
    tool.set_openai_tool_schema.assert_not_called()
    prepare_actions(graph, 'DeepSeek-V4.1-Flash')
    updated = tool.set_openai_tool_schema.call_args.args[0]
    assert updated == {**original, 'function': {**original['function'], 'strict': False}}
    assert original['function']['strict'] is True


@pytest.mark.parametrize('outcome', [RuntimeError('private provider error'), None])
def test_oasis_suppressed_model_error_is_not_success(outcome):
    from scripts.simulation_actions import prepare_actions, SimulationActionError
    agent = SimpleNamespace(action_tools=[], perform_action_by_llm=AsyncMock(return_value=outcome))
    prepare_actions(SimpleNamespace(get_agents=lambda: [(0, agent)]), 'other-model')
    with pytest.raises(SimulationActionError) as err:
        asyncio.run(agent.perform_action_by_llm())
    assert 'private provider error' not in str(err.value)


def test_explicit_do_nothing_remains_a_valid_model_action():
    from scripts.simulation_actions import prepare_actions
    completed = SimpleNamespace(info={'tool_calls': ['do_nothing']})
    call = AsyncMock(return_value=completed)
    agent = SimpleNamespace(action_tools=[], perform_action_by_llm=call)
    prepare_actions(SimpleNamespace(get_agents=lambda: [(0, agent)]), 'DeepSeek-V4.1-Flash')
    assert asyncio.run(agent.perform_action_by_llm()) is completed
    call.assert_awaited_once()


def test_multiple_initial_posts_for_same_agent_share_one_step():
    from scripts.simulation_actions import seed_posts
    agent = object()
    env = SimpleNamespace(agent_graph=SimpleNamespace(get_agent=lambda index: agent), step=AsyncMock())
    posts = [{'poster_agent_id': 0, 'content': text} for text in ('慢七分钟', '记得带伞')]
    count = asyncio.run(seed_posts(env, posts, SimpleNamespace, 'create_post'))
    assert count == 2
    env.step.assert_awaited_once()
    assert [item.action_args['content'] for item in env.step.call_args.args[0][agent]] == ['慢七分钟', '记得带伞']


def test_runner_never_copies_private_logs_into_failed_state(monkeypatch, tmp_path):
    from app.services.simulation_runner import SimulationRunner as Runner, SimulationRunState, RunnerStatus
    sid = 'fixture'
    folder = tmp_path / sid
    folder.mkdir()
    (folder/'simulation.log').write_text('private manuscript and provider error', encoding='utf-8')
    state = SimulationRunState(sid, runner_status=RunnerStatus.RUNNING)
    monkeypatch.setattr(Runner, 'RUN_STATE_DIR', str(tmp_path))
    monkeypatch.setattr(Runner, 'get_run_state', lambda _: state)
    monkeypatch.setattr(Runner, '_save_run_state', lambda _: None)
    monkeypatch.setattr(Runner, '_processes', {sid: SimpleNamespace(returncode=3, poll=lambda: 3)})
    Runner._monitor_simulation(sid)
    assert state.runner_status == RunnerStatus.FAILED
    assert 'private manuscript' not in state.error
    assert '模型' in state.error


def test_seed_cursor_does_not_replay_preloaded_posts_as_model_actions(tmp_path):
    import json
    import sqlite3
    from scripts.simulation_actions import record_initial_round
    from scripts.action_logger import PlatformActionLogger
    path = tmp_path / 'actions.db'
    with sqlite3.connect(path) as db:
        db.execute('create table trace (user_id integer, action text, info text)')
        db.executemany('insert into trace values(?,?,?)', [(0,'sign_up','{}'),(0,'create_post','{}'),(0,'create_post','{}')])
    def get_actions(path, last_rowid, names):
        with sqlite3.connect(path) as db:
            rows = db.execute('select rowid,user_id,action from trace where rowid>? order by rowid', (last_rowid,)).fetchall()
        return [dict(agent_name=names[uid],agent_id=uid,action_type=kind.upper(),action_args={})
                for _,uid,kind in rows if kind!='sign_up'], rows[-1][0]
    log = PlatformActionLogger('twitter', str(tmp_path))
    names = {0:'江秋'}
    total, cursor = record_initial_round(path, names, log, get_actions, expected=2)
    assert total == 2 and cursor == 3
    with sqlite3.connect(path) as db:
        db.execute("insert into trace values(0, 'do_nothing', '{}')")
    actions, _ = get_actions(path,cursor,names)
    assert [a['action_type'] for a in actions] == ['DO_NOTHING']
    events = [json.loads(line) for line in (tmp_path / 'twitter' / 'actions.jsonl').read_text().splitlines()]
    assert sum(e.get('action_type')=='CREATE_POST' and e['round']==0 for e in events)==2
    assert events[-1]['event_type']=='round_end' and events[-1]['actions_count']==2
    with pytest.raises(RuntimeError):
        record_initial_round(path,names,log,get_actions,expected=3)


def test_log_rounds_honor_interval_and_max_rounds(tmp_path):
    import json
    from scripts.action_logger import PlatformActionLogger
    log = PlatformActionLogger('twitter', str(tmp_path))
    config = {'time_config': {'total_simulation_hours': 2, 'minutes_per_round': 60}}
    log.log_simulation_start(config)
    log.log_round_end(1, 1)
    log.log_simulation_start(config, max_rounds=1)
    entries = [json.loads(line) for line in (tmp_path/'twitter'/'actions.jsonl').read_text().splitlines()]
    assert entries[0]['total_rounds'] == 2
    assert entries[1]['simulated_hours'] == 1
    assert entries[2]['total_rounds'] == 1


def test_full_install_runs_the_packaged_simulation_before_upload():
    from pathlib import Path
    base = Path(__file__).resolve().parents[2]
    workflow = (base / '.github/workflows/windows.yml').read_text(encoding='utf-8')
    command = 'python scripts/windows/check_simulation.py $engine'
    assert command in workflow
    assert workflow.index('Incomplete installation') < workflow.index(command) < workflow.index('Upload tested Windows files')
    guard = workflow[workflow.index('Incomplete installation'):workflow.index(command)]
    assert "if ($env:EDITION -eq 'full')" in guard
    assert not (base / 'backend/scripts/check_simulation.py').exists()
