"""Check the two install profiles without downloading or importing model runtimes."""
from pathlib import Path
import tomllib


BACKEND = Path(__file__).resolve().parents[1]


def test_social_simulation_is_an_opt_in_extra():
    project = tomllib.loads((BACKEND / 'pyproject.toml').read_text())['project']
    packages = {'camel-oasis==0.2.5', 'camel-ai==0.2.78'}
    assert packages.isdisjoint(project['dependencies'])
    assert packages <= set(project['optional-dependencies']['simulation'])


def test_capabilities_require_all_runtime_modules(monkeypatch):
    from flask import Flask
    from importlib import util
    from app.api import system_bp

    app = Flask(__name__)
    app.register_blueprint(system_bp, url_prefix='/api/system')
    client = app.test_client()
    modules = {'oasis', 'camel', 'torch', 'sentence_transformers'}
    original = util.find_spec
    present = set()
    monkeypatch.setattr(util, 'find_spec', lambda name: (
        (object() if name in present else None) if name in modules else original(name)))
    for available in [set(), modules - {'torch'}, modules]:
        present.clear()
        present.update(available)
        response = client.get('/api/system/capabilities')
        assert response.status_code == 200
        assert response.get_json()['data']['social_simulation'] is (available == modules)


def test_missing_simulation_stops_early_but_keeps_history_and_writing(monkeypatch, tmp_path):
    from flask import Flask
    from importlib import util
    from app.api import novel_bp, simulation_bp
    from app.models import NovelProjectManager
    from app.services.simulation_manager import SimulationManager

    monkeypatch.setattr(NovelProjectManager, 'NOVEL_PROJECTS_DIR', str(tmp_path / 'novels'))
    monkeypatch.setattr(SimulationManager, 'SIMULATION_DATA_DIR', str(tmp_path / 'simulations'))
    app = Flask(__name__)
    app.register_blueprint(simulation_bp, url_prefix='/api/simulation')
    app.register_blueprint(novel_bp, url_prefix='/api/novel')
    client = app.test_client()
    original = util.find_spec
    monkeypatch.setattr(util, 'find_spec', lambda name: None if name == 'oasis' else original(name))
    for path in ['create', 'prepare', 'start', 'interview', 'interview/batch', 'interview/all']:
        response = client.post('/api/simulation/' + path, json={}, headers={'Accept-Language': 'en'})
        assert response.status_code == 409, path
        assert response.json['code'] == 'simulation_not_installed'
        assert 'simulation' in response.json['error'].lower()
    assert '推演' in client.post('/api/simulation/create', json={}).json['error']
    assert client.get('/api/simulation/list').status_code == 200
    assert client.post('/api/novel/project', json={'name': '长夜'}).status_code == 200
    assert client.post('/api/novel/simulate', json={}).status_code == 400

    # With the extra present, the original run endpoint validates its payload.
    monkeypatch.setattr(util, 'find_spec', lambda name: object())
    assert client.post('/api/simulation/start', json={}).status_code == 400
