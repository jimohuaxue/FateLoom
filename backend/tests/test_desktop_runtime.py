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


def test_desktop_download_recovers_from_503_but_never_accepts_wrong_bytes(tmp_path, monkeypatch):
    import hashlib
    import io
    import time
    from urllib.error import HTTPError
    import pytest

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts/windows'))
    import build_desktop

    # Use a local build input as the fixture. No requests leave this test.
    payload = Path(build_desktop.__file__).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    calls = []

    def open_input(request, timeout):
        url = getattr(request, 'full_url', request)
        calls.append(url)
        if len(calls) == 1:
            raise HTTPError(url, 503, 'Backend.max_conn reached', {}, None)
        return io.BytesIO(payload)

    monkeypatch.setattr(time, 'sleep', lambda _: None)
    monkeypatch.setattr(build_desktop.urllib.request, 'urlopen', open_input)
    dest = tmp_path / 'checked.bin'
    primary = 'https://example.invalid/source'
    build_desktop.download(primary, dest, digest)
    assert dest.read_bytes() == payload and calls == [primary, primary]
    dest.unlink()
    calls.clear()
    alternate = 'https://example.invalid/alternate'
    build_desktop.download(primary, dest, digest, fallback=alternate)
    assert dest.read_bytes() == payload and calls == [primary, alternate]
    dest.unlink()
    with pytest.raises(RuntimeError, match='Checksum mismatch'):
        build_desktop.download(primary, dest, '0' * 64)
    assert not dest.exists()
