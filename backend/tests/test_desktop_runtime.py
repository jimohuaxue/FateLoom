"""Desktop data must survive updates and never depend on the install directory."""
import os
from pathlib import Path
import subprocess
import sys


def test_simulation_storage_uses_user_data(tmp_path):
    env = dict(os.environ, FATELOOM_DATA_DIR=str(tmp_path),
               FATELOOM_LOG_DIR=str(tmp_path / "logs"), TIMELINE_DATABASE_URL="none")
    subprocess.run([sys.executable, "-c", """
from app.config import Config
from app.services.simulation_manager import SimulationManager
from app.services.simulation_runner import SimulationRunner
from pathlib import Path
assert Path(SimulationManager.SIMULATION_DATA_DIR).resolve() == Path(SimulationRunner.RUN_STATE_DIR).resolve() == Path(Config.DATA_DIR) / 'uploads' / 'simulations'
"""], cwd=Path(__file__).resolve().parents[1], env=env, check=True)


def test_windows_exports_keep_heavy_packages_in_full_edition(tmp_path, monkeypatch):
    import shutil
    import pytest

    if not shutil.which('uv'):
        pytest.skip('Dependency export needs the uv build tool')
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts/windows'))
    import build_desktop

    heavy = {'camel-ai', 'camel-oasis', 'torch', 'transformers', 'sentence-transformers', 'scikit-learn'}
    for edition in ('writing', 'full'):
        lock = tmp_path / f'{edition}.txt'
        build_desktop.export_runtime_requirements(lock, edition)
        packages = {line.split('==')[0] for line in lock.read_text().splitlines() if '==' in line}
        assert {'openai', 'flask', 'pymupdf'} <= packages
        assert heavy & packages == (heavy if edition == 'full' else set())


def test_writing_build_uses_a_hash_pinned_windows_runtime_source(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts/windows'))
    import build_desktop

    requirement = build_desktop.runtime_dll_requirement()
    assert requirement.startswith('scikit-learn==')
    assert len(requirement.split('--hash=sha256:')[1].strip()) == 64
