"""Guards for the public Electron release, using small local test artifacts."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def release(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/windows'))
    import release_assets
    return release_assets


def test_windows_release_has_one_desktop_version(release):
    version = json.loads((ROOT / 'desktop/package.json').read_text())['version']
    assert release.version_for_tag('v' + version) == version
    for tag in ('v0.1', 'latest', 'v1.0.0-rc1', 'v99.99.99', 'v1.2.3/other', 'v' + version + '\n'):
        with pytest.raises(ValueError):
            release.version_for_tag(tag)


def test_only_electron_is_a_desktop_target():
    workflow = (ROOT / '.github/workflows/windows.yml').read_text()
    assert 'webview2' not in workflow.lower()
    assert 'pyinstaller' not in (ROOT / 'scripts/windows/build.ps1').read_text().lower()
    assert 'build_desktop.py' in (ROOT / 'scripts/windows/build.ps1').read_text()
    assert 'AppVersion={#' in (ROOT / 'installer/windows/desktop.iss').read_text(encoding='utf-8-sig')
    assert 'FateLoom-0.1.0-' not in (ROOT / 'scripts/windows/build_desktop.py').read_text()
    assert not (ROOT / 'spikes/webview2/build.py').exists()


def fixture_artifacts(base, version, sha):
    for label in ('Writing', 'Full'):
        path = base / f'FateLoom-{label.lower()}-Windows-x64'
        path.mkdir(parents=True)
        prefix = f'FateLoom-{version}-{label}-Windows-x64'
        (path / f'{prefix}-Setup.exe').write_bytes(b'MZ' + label.encode())
        with ZipFile(path / f'{prefix}-Portable.zip', 'w') as payload:
            payload.writestr('FateLoom/FateLoom.exe', b'MZ')
            payload.writestr('FateLoom/resources/app/main.cjs', b'')
            payload.writestr('FateLoom/resources/engine/runtime/python.exe', b'MZ')
            payload.writestr('FateLoom/resources/app/package.json', json.dumps({'version': version}))
            if label == 'Full':
                payload.writestr('FateLoom/resources/engine/runtime/Lib/site-packages/oasis/__init__.py', b'')
        with ZipFile(path / f'FateLoom-{version}-Source.zip', 'w') as source:
            source.comment = sha.encode()
            source.writestr('FateLoom/LICENSE', b'test')
        checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n' for p in path.iterdir())
        (path / 'SHA256SUMS.txt').write_text(checks, encoding='ascii')


def test_publish_only_verified_downloads(tmp_path, release):
    release.check_paths(['FateLoom/resources/engine/runtime/Lib/site-packages/openai/resources/uploads/__init__.py'])
    version, sha = release.desktop_version(), 'a' * 40
    base, dest = tmp_path / 'jobs', tmp_path / 'public'
    fixture_artifacts(base, version, sha)
    release.collect('v' + version, sha, base, dest)
    names = {p.name for p in dest.iterdir()}
    assert names == {'SHA256SUMS.txt', f'FateLoom-{version}-Source.zip'} | {
        f'FateLoom-{edition}-Windows-x64-{item}' for edition in ('Writing','Full')
        for item in ('Setup.exe','Portable.zip')}
    checks = (dest / 'SHA256SUMS.txt').read_text().splitlines()
    assert len(checks) == 5
    for line in checks:
        digest, name = line.split('  ')
        assert hashlib.sha256((dest / name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize('defect', ['sha', 'missing', 'tamper', 'extra', 'manifest'])
def test_fails_closed_before_publication(tmp_path, release, defect):
    version, sha = release.desktop_version(), 'a' * 40
    base, dest = tmp_path / 'jobs', tmp_path / 'release'
    fixture_artifacts(base, version, sha)
    full = base / 'FateLoom-full-Windows-x64'
    if defect == 'sha':
        sha = 'b' * 40
    elif defect == 'missing':
        next(full.glob('*.exe')).unlink()
    elif defect == 'tamper':
        next(full.glob('*.exe')).write_bytes(b'changed')
    elif defect == 'extra':
        (full / 'unexpected.exe').touch()
    else:
        (full / 'SHA256SUMS.txt').write_text('a' * 64 + '  ../outside')
    with pytest.raises(ValueError):
        release.collect('v' + version, sha, base, dest)
    assert not dest.exists()


def test_display_desktop_version_on_home():
    for language in ('en', 'zh'):
        labels = json.loads((ROOT / f'locales/{language}.json').read_text(encoding='utf-8'))
        assert '{version}' in labels['home']['version']
    assert 'VITE_FATELOOM_VERSION' in (ROOT / 'scripts/windows/build_desktop.py').read_text()
    assert 'VITE_FATELOOM_VERSION' in (ROOT / 'frontend/src/views/Home.vue').read_text()


@pytest.mark.parametrize('tool', ['workspace_check.js', 'interruption_fixture.py', 'interruption_check.js',
                                  'check_credentials.py', 'check_simulation.py', 'test_upgrade.py', '.env.local', '.env.bak',
                                  'logs/desktop.log', 'logs/engine.log.1', 'fateloom.sqlite3-wal',
                                  'uploads/novel_chapters/sample/usage.json', 'secrets/llm_api_key'])
def test_never_publish_test_instrumentation(tmp_path, release, tool):
    version, sha = release.desktop_version(), 'a' * 40
    base, dest = tmp_path / 'jobs', tmp_path / 'release'
    fixture_artifacts(base, version, sha)
    folder = base / 'FateLoom-writing-Windows-x64'
    archive = next(folder.glob('*Portable.zip'))
    with ZipFile(archive, 'a') as payload:
        payload.writestr('FateLoom/resources/engine/backend/' + tool, b'test')
    checks = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                     for p in folder.iterdir() if p.suffix != '.txt')
    (folder / 'SHA256SUMS.txt').write_text(checks, encoding='ascii')
    with pytest.raises(ValueError, match='private files'):
        release.collect('v' + version, sha, base, dest)
    assert not dest.exists()
