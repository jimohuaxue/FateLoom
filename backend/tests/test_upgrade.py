"""Exercise Windows QA helpers without executing an installer or reading a user profile."""
from contextlib import closing
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / 'scripts/windows'


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import test_workspace
    return test_workspace


@pytest.fixture
def upgrade(workspace):
    spec = importlib.util.spec_from_file_location('windows_upgrade', SCRIPTS / 'test_upgrade.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_upgrade_cli_refuses_local_execution(tmp_path):
    result = subprocess.run([sys.executable, SCRIPTS / 'test_upgrade.py', 'writing', tmp_path],
                            cwd=tmp_path, env={}, capture_output=True, text=True)
    assert result.returncode and 'GitHub-hosted Windows' in result.stderr
    assert not list(tmp_path.iterdir())


def test_upgrade_refuses_self_hosted_before_reading_artifacts(upgrade, monkeypatch, tmp_path):
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('RUNNER_OS', 'Windows')
    monkeypatch.setenv('RUNNER_TEMP', str(tmp_path))
    monkeypatch.setenv('FL_RUNNER_ENVIRONMENT', 'self-hosted')
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(upgrade, 'candidate', lambda *args: pytest.fail('read candidate'))
    with pytest.raises(SystemExit, match='GitHub-hosted Windows'):
        upgrade.run_upgrade('writing', tmp_path, tmp_path / 'stage')
    assert not list(tmp_path.iterdir())


def test_local_release_source_reopens_in_current_engine(upgrade, tmp_path):
    """Supplement the native installer job on checkouts that already have the release tag."""
    from io import BytesIO
    from zipfile import ZipFile
    tag = 'refs/tags/v0.1.0'
    if not shutil.which('git') or subprocess.run(
            ['git', 'show-ref', '--verify', '--quiet', tag], cwd=ROOT).returncode:
        pytest.skip('No local v0.1.0 tag in this checkout')
    commit = subprocess.check_output(['git', 'rev-parse', tag + '^{commit}'], cwd=ROOT, text=True).strip()
    assert commit == '0ae61e1f0a4dfb4cb57dcf1a48bbfa376383b3ec'
    archive = subprocess.check_output(['git', 'archive', '--format=zip', commit, 'backend/app',
                                       'backend/scripts', 'backend/migrations', 'locales'], cwd=ROOT)
    old, data = tmp_path / '旧版 引擎', tmp_path / '临时 作者/FateLoom'
    with ZipFile(BytesIO(archive)) as package:
        package.extractall(old)
    upgrade.probe(old, data, create=True, python=sys.executable)
    original = upgrade.snapshot(data)
    for root in (old, ROOT):
        upgrade.probe(root, data, create=False, python=sys.executable)
        upgrade.verify(data, original)


def test_upgrade_preserves_every_record_and_attachment(upgrade, tmp_path):
    data = tmp_path / '临时 作者' / 'FateLoom'
    upgrade.probe(ROOT, data, create=True, python=sys.executable)
    original = upgrade.snapshot(data)
    upgrade.probe(ROOT, data, create=False, python=sys.executable)
    upgrade.verify(data, original)
    with pytest.raises(FileExistsError):
        upgrade.probe(ROOT, data, create=True, python=sys.executable)
    db = data / 'uploads/fateloom.sqlite3'
    with closing(sqlite3.connect(db)) as conn:
        for kind in ('chapter', 'draft', 'version', 'project', 'materials'):
            key, payload = conn.execute('SELECT doc_key, payload FROM fl_documents WHERE kind=?', (kind,)).fetchone()
            conn.execute('UPDATE fl_documents SET payload=? WHERE doc_key=?', ('{}', key))
            conn.commit()
            with pytest.raises(RuntimeError, match='library'):
                upgrade.verify(data, original)
            conn.execute('UPDATE fl_documents SET payload=? WHERE doc_key=?', (payload, key))
            conn.commit()
    attachment = next(data.rglob('files/*.txt'))
    attachment.write_bytes(b'x' * attachment.stat().st_size)
    with pytest.raises(RuntimeError, match='attachment'):
        upgrade.verify(data, original)
    attachment.unlink()
    with pytest.raises(RuntimeError, match='attachment'):
        upgrade.verify(data, original)


@pytest.mark.parametrize('edition', ['writing', 'full'])
def test_wrong_baseline_bytes_never_run(upgrade, tmp_path, edition, monkeypatch):
    import io
    import urllib.request
    requests = []

    def wrong_bytes(url, timeout):
        requests.append(url)
        return io.BytesIO(b'wrong installer')

    monkeypatch.setattr(urllib.request, 'urlopen', wrong_bytes)
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: pytest.fail('installer executed'))
    with pytest.raises(RuntimeError, match='Checksum mismatch'):
        upgrade.baseline(edition, tmp_path)
    assert requests == ['https://github.com/jimohuaxue/FateLoom/releases/download/v0.1.0/'
                        f'FateLoom-{edition.title()}-Windows-x64-Setup.exe']
    assert not list(tmp_path.iterdir())


def test_only_matching_candidate_runtime_and_artifacts(upgrade, tmp_path):
    version = '0.1.1'
    stem = 'FateLoom-0.1.1-Writing-Windows-x64'
    files = [tmp_path / (stem + suffix) for suffix in ('-Setup.exe', '-Portable.zip')]
    for path in files:
        path.write_bytes(path.name.encode())
    manifest = ''.join(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n' for path in files)
    (tmp_path / 'SHA256SUMS.txt').write_text(manifest, encoding='ascii')
    assert upgrade.candidate(tmp_path, 'writing', version) == tuple(files)
    files[0].write_bytes(b'wrong binary')
    with pytest.raises(ValueError, match='checksum'):
        upgrade.candidate(tmp_path, 'writing', version)
    with pytest.raises(ValueError, match='newer'):
        upgrade.candidate(tmp_path, 'writing', '0.1.0')

    app = tmp_path / '桌面 程序'
    for name in ('FateLoom.exe', 'resources/app/main.cjs', 'resources/engine/runtime/python.exe',
                 'resources/engine/backend/window_server.py', 'resources/engine/frontend/dist/index.html'):
        path = app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    (app / 'resources/app/package.json').write_text(json.dumps({'version': version}))
    with pytest.raises(ValueError, match='edition'):
        upgrade.runtime(app, 'full', version)
    with pytest.raises(ValueError, match='version'):
        upgrade.runtime(app, 'writing', '0.1.0')
    installed = upgrade.runtime(app, 'writing', version)
    (app / 'resources/engine/runtime/python.exe').write_bytes(b'different')
    assert upgrade.runtime(app, 'writing', version) != installed


def test_workflow_blocks_publish_until_upgrade_and_credentials_pass():
    workflow = (ROOT / '.github/workflows/windows.yml').read_text(encoding='utf-8')
    command = 'python scripts/windows/check_credentials.py $engine'
    assert workflow.count(command) == 1
    assert command + '\n          if ($LASTEXITCODE) { exit $LASTEXITCODE }' in workflow
    assert workflow.index('Incomplete installation') < workflow.index(command) < workflow.index('test_workspace.py')
    job = workflow.split('\n  upgrade:\n')[1].split('\n  prepare:\n')[0]
    assert 'runs-on: windows-2025' in job and 'needs: build' in job
    assert 'runner.environment' in job and 'python scripts/windows/test_upgrade.py' in job
    assert 'needs: [verify, build, upgrade]' in workflow


def test_launch_failure_reports_only_fixed_phases(workspace, monkeypatch, tmp_path, capsys):
    report = tmp_path / 'round-1'
    secret = 'private profile data'

    class Process:
        pid = 123
        returncode = 1

        def poll(self):
            return self.returncode

    def spawn(*args, **kwargs):
        (report / 'engine-ready').touch()
        (report / 'failed').write_text(secret)
        (report / secret).touch()
        return Process()

    monkeypatch.setattr(workspace.subprocess, 'Popen', spawn)
    monkeypatch.setattr(workspace, 'windows', lambda *args, **kwargs: ['dialog'])
    with pytest.raises(RuntimeError) as exc:
        workspace.launch(tmp_path, tmp_path / 'FateLoom', report, 1)
    message = str(exc.value) + capsys.readouterr().out
    assert secret not in message
    assert all(token in message for token in ('round=1', 'engine-ready', 'home', 'dialog'))


def test_instrumented_main_keeps_guards_and_filters_errors(workspace, tmp_path):
    main = tmp_path / 'main.cjs'
    original = (ROOT / 'desktop/main.cjs').read_text(encoding='utf-8')
    main.write_text(original, encoding='utf-8')
    workspace.instrument_main(main)
    source = main.read_text(encoding='utf-8')
    assert 'uncaughtExceptionMonitor' in source and 'uncaughtExceptionMonitor' not in original
    assert "details.requestHeaders['X-FateLoom-Window']=nonce" in source
    assert 'sandbox:true,contextIsolation:true,nodeIntegration:false,webSecurity:true' in source
    with pytest.raises(ValueError):
        workspace.instrument_main(main)
    if shutil.which('node'):
        subprocess.run(['node', '--check', main], check=True)


def test_read_only_upgrade_observer_only_modifies_a_copy(upgrade, tmp_path, monkeypatch):
    original = tmp_path / '安装 版'
    main = original / 'resources/app/main.cjs'
    server = original / 'resources/engine/backend/window_server.py'
    index = original / 'resources/engine/frontend/dist/index.html'
    for path in (main, server, index):
        path.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / 'desktop/main.cjs', main)
    shutil.copyfile(ROOT / 'backend/window_server.py', server)
    index.write_text('<body></body>', encoding='utf-8')
    observed = []

    def launch(folder, data, report, index):
        observed.append((data, index))
        assert folder != original
        script = folder / 'resources/engine/frontend/dist/workspace_check.js'
        probe = script.read_text(encoding='utf-8')
        assert '/draft' in probe and '/versions' in probe and 'save-manuscript' not in probe
        if shutil.which('node'):
            subprocess.run(['node', '--check', script], check=True)

    monkeypatch.setattr(upgrade, 'launch', launch)
    data = tmp_path / '临时 作者/FateLoom'
    upgrade.reopen_gui(original, data, tmp_path)
    assert observed == [(data, 4)]
    assert main.read_bytes() == (ROOT / 'desktop/main.cjs').read_bytes()
    assert server.read_bytes() == (ROOT / 'backend/window_server.py').read_bytes()
    assert not index.with_name('workspace_check.js').exists()


def test_late_error_cannot_pass_a_clean_relaunch(workspace, tmp_path, monkeypatch, capsys):
    report = tmp_path / 'round-1'

    class Process:
        pid = 123
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            (report / 'uncaught').touch()
            (report / 'engine-exit-ok').touch()
            self.returncode = 0

    def spawn(*args, **kwargs):
        for name in ('home', 'editor', 'writing', 'done'):
            (report / name).touch()
        return Process()

    monkeypatch.setattr(workspace.subprocess, 'Popen', spawn)
    monkeypatch.setattr(workspace, 'windows', lambda *args, **kwargs: ['window'])
    with pytest.raises(RuntimeError, match='Unclean'):
        workspace.launch(tmp_path, tmp_path / 'FateLoom', report, 1)
    trace = capsys.readouterr().out
    assert 'uncaught' in trace and 'engine-exit-ok' in trace and 'PASS' not in trace


def test_child_profile_drops_inherited_provider_and_storage_settings(workspace, tmp_path, monkeypatch):
    keys = ('LLM_API_KEY_FILE', 'LLM_BOOST_API_KEY_FILE', 'OPENAI_API_KEY', 'FATELOOM_TARGET_DATABASE_URL',
            'LLM_BASE_URL', 'FATELOOM_WINDOW_SERVER', 'FATELOOM_UPLOAD_FOLDER')
    for key in keys:
        monkeypatch.setenv(key, 'private override')
    env = workspace.isolated_env(tmp_path)
    assert all(env.get(key) != 'private override' for key in keys)
    assert env['FATELOOM_UPLOAD_FOLDER'] == str(tmp_path / 'uploads') and env['FATELOOM_STORAGE'] == 'sqlite'
