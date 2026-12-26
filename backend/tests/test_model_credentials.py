"""Offline tests. Each profile and key is disposable, even on Windows."""
import os
from pathlib import Path
import secrets
import subprocess
import sys

import pytest


MAIN = 'LLM_API_KEY'
BOOST = 'LLM_BOOST_API_KEY'
SETTINGS = '/api/settings'


def disposable_key():
    return secrets.token_urlsafe(32)


@pytest.fixture
def profile(tmp_path, monkeypatch):
    for name in (MAIN, BOOST, MAIN + '_FILE', BOOST + '_FILE', 'FATELOOM_WINDOW_SERVER'):
        monkeypatch.delenv(name, raising=False)
    for name, value in {'FATELOOM_DATA_DIR': tmp_path, 'FATELOOM_LOG_DIR': tmp_path / 'logs',
                        'FATELOOM_UPLOAD_FOLDER': tmp_path / 'uploads', 'FATELOOM_STORAGE': 'sqlite',
                        'FATELOOM_DATABASE_URL': '', 'TIMELINE_DATABASE_URL': 'none',
                        'LOCAL_GRAPH_DIR': ''}.items():
        monkeypatch.setenv(name, str(value))
    (tmp_path / '.env').touch()
    return tmp_path


def test_secret_file_wins_on_startup_and_reaches_simulations(profile):
    values = {name: disposable_key() for name in (MAIN, BOOST)}
    env = os.environ.copy()
    for name, value in values.items():
        secret_file = profile / name
        secret_file.write_bytes(value.encode() + b'\r\n')
        env[name + '_FILE'] = str(secret_file)
    (profile / '.env').write_text(''.join(f'{name}={disposable_key()}\n' for name in values)
                                  + 'LLM_API_KEY_FILE=ignored\nFATELOOM_WINDOW_SERVER=1\n')
    result = subprocess.run([sys.executable, '-B', '-c', '''
import os
from pathlib import Path
from app.config import Config
for name in ('LLM_API_KEY', 'LLM_BOOST_API_KEY'):
    expected = (Path(Config.DATA_DIR) / name).read_text().strip()
    assert getattr(Config, name) == os.environ[name] == expected
'''], cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, timeout=30)
    assert not any(value.encode() in result.stdout + result.stderr for value in values.values())
    assert result.returncode == 0


@pytest.fixture
def setup_api(profile, monkeypatch):
    from flask import Flask
    from app.api import settings, settings_bp
    from app.config import Config
    from app.model_credentials import ModelCredentials

    monkeypatch.setattr(Config, 'DATA_DIR', str(profile))
    monkeypatch.setattr(Config, 'LLM_MODEL_NAME', 'offline')
    monkeypatch.setenv('LLM_MODEL_NAME', 'offline')
    for name in (MAIN, BOOST):
        monkeypatch.setenv(name, '')
        monkeypatch.setattr(Config, name, '')

    def start(*, desktop=False, vault=None):
        kwargs = {} if vault is None else {'vault': vault}
        storage = ModelCredentials(profile, desktop=desktop, **kwargs)
        monkeypatch.setattr(settings, 'credentials', storage, raising=False)
        for name in (MAIN, BOOST):
            setattr(Config, name, os.environ[name])
        app = Flask(__name__)
        app.config.from_object(Config)
        app.register_blueprint(settings_bp, url_prefix=SETTINGS)
        return app.test_client()
    return start


def test_server_keeps_env_saves_and_masks_even_short_keys(setup_api, profile):
    from dotenv import dotenv_values
    from app.config import Config
    client = setup_api()
    keys = {MAIN: disposable_key(), BOOST: secrets.token_hex(3)}
    assert client.post(SETTINGS, json={k.lower(): v for k, v in keys.items()}).json['success']
    response = client.get(SETTINGS)
    data = response.json['data']
    for name, value in keys.items():
        assert value.encode() not in response.data
        assert data[name.lower()] == '****'
        assert data['credentials'][name.lower()]['source'] == 'env'
        assert getattr(Config, name) == os.environ[name] == client.application.config[name] == value
    assert not data['credentials']['desktop']
    assert client.post(SETTINGS, json={'llm_api_key': '    ', 'llm_boost_api_key': '****'}).json['success']
    assert dotenv_values(profile / '.env') == keys
    assert client.post(SETTINGS + '/credentials/copy', json={'key': MAIN.lower()}).status_code == 409


@pytest.mark.parametrize('state', ['valid', 'empty', 'unreadable', 'multiline'])
def test_secret_file_is_read_only_and_never_falls_back(state, setup_api, profile, monkeypatch):
    path = profile / 'secret'
    value = disposable_key() if state == 'valid' else ''
    if state != 'unreadable':
        path.write_text(value if state != 'multiline' else disposable_key() + '\n\n')
    before = path.read_bytes() if path.exists() else None
    monkeypatch.setenv(MAIN + '_FILE', str(path))
    monkeypatch.setenv(MAIN, disposable_key())
    client = setup_api()
    assert os.environ[MAIN] == value
    response = client.get(SETTINGS)
    assert str(path).encode() not in response.data
    status = response.json['data']['credentials']['llm_api_key']
    assert status['source'] == ('file' if value else 'file_error')
    assert status['read_only']
    payload = {'llm_api_key': disposable_key(), 'llm_boost_api_key': disposable_key()}
    assert client.post(SETTINGS, json=payload).status_code == 409
    assert (profile / '.env').read_bytes() == b''
    assert os.environ[MAIN] == value and not os.environ[BOOST]
    assert (path.read_bytes() if path.exists() else None) == before
    assert client.post(SETTINGS, json={'llm_model_name': 'offline-changed'}).json['success']


class MemoryVault:
    def __init__(self, **initial):
        self.values = initial
        self.fail = None

    def read(self, name):
        if self.fail == 'read':
            raise OSError(self.values.get(name))
        return self.values.get(name)

    def write(self, name, value):
        if self.fail == 'write':
            raise OSError(value)
        self.values[name] = disposable_key() if self.fail == 'verify' else value


def test_credential_targets_use_resolved_profile_and_slot(profile):
    from app.model_credentials import WindowsVault
    a = WindowsVault(profile)
    b = WindowsVault(profile / 'subdir' / '..')
    c = WindowsVault(profile / '另一个书库')
    assert a.target(MAIN) == b.target(MAIN)
    assert len({a.target(MAIN), a.target(BOOST), c.target(MAIN)}) == 3
    assert str(profile) not in a.target(MAIN)
    with pytest.raises(ValueError):
        a.target('OTHER')


def test_desktop_saves_both_only_to_vault_and_reopens(setup_api, profile, monkeypatch):
    from app.config import Config
    vault = MemoryVault()
    client = setup_api(desktop=True, vault=vault)
    keys = {k: disposable_key() for k in (MAIN, BOOST)}
    form = {k.lower(): v for k, v in keys.items()}
    assert client.post(SETTINGS, json={**form, 'llm_max_tokens': 1}).status_code == 400
    assert not vault.values
    assert client.post(SETTINGS, json={**form, 'llm_model_name': 'test'}).json['success']
    assert vault.values == keys
    for name in keys:
        assert getattr(Config, name) == os.environ[name] == client.application.config[name] == keys[name]
        assert keys[name].encode() not in (profile / '.env').read_bytes()
        monkeypatch.setenv(name, disposable_key())
    client = setup_api(desktop=True, vault=vault)
    response = client.get(SETTINGS)
    data = response.json['data']
    assert data['credentials']['desktop']
    for name, value in keys.items():
        assert value.encode() not in response.data
        assert data[name.lower()] == '****'
        assert data['credentials'][name.lower()]['source'] == 'vault'
        assert getattr(Config, name) == os.environ[name] == value


@pytest.mark.parametrize('fault', ['read', 'write', 'verify'])
def test_vault_fault_never_falls_back_or_logs(fault, setup_api, profile, monkeypatch, caplog):
    legacy, new = disposable_key(), disposable_key()
    path = profile / '.env'
    path.write_text(f'{MAIN}={legacy}\n')
    before = path.read_bytes()
    monkeypatch.setenv(MAIN, legacy)
    vault = MemoryVault()
    vault.fail = fault
    client = setup_api(desktop=True, vault=vault)
    if fault == 'read':
        assert not os.environ[MAIN]
        assert client.get(SETTINGS).json['data']['credentials'][MAIN.lower()]['source'] == 'vault_error'
    response = client.post(SETTINGS, json={'llm_api_key': new, 'llm_model_name': 'changed'})
    assert response.status_code == 409 and not response.json['success']
    assert new not in response.text + caplog.text and legacy not in response.text + caplog.text
    assert path.read_bytes() == before and os.environ[MAIN] != new


def test_model_list_error_does_not_echo_credentials(setup_api, monkeypatch):
    from app.api import settings
    key = disposable_key()

    def fail(**kwargs):
        raise RuntimeError(kwargs['api_key'])

    monkeypatch.setattr(settings, 'OpenAI', fail)
    response = setup_api().post(SETTINGS + '/fetch-models', json={'api_key': key})
    assert not response.json['success'] and key not in response.text


def migrate(client, action, name, **params):
    return client.post(SETTINGS + '/credentials/' + action, json={'key': name.lower(), **params})


@pytest.mark.parametrize('name', [MAIN, BOOST])
def test_legacy_copy_then_confirmed_cleanup_only_of_selected_key(name, setup_api, profile, monkeypatch):
    other = BOOST if name == MAIN else MAIN
    value = disposable_key()
    monkeypatch.setenv(name, value)
    prefix = b'# keep\r\n\r\n'
    suffix = f"{other}='{disposable_key()}'\r\nUNRELATED='line one\r\nline two'".encode()
    before = prefix + f"export {name} = '{value}' # legacy\r\n".encode() + suffix
    path = profile / '.env'
    path.write_bytes(before)
    vault = MemoryVault()
    client = setup_api(desktop=True, vault=vault)
    data = client.get(SETTINGS).json['data']['credentials'][name.lower()]
    assert data['source'] == 'env' and data['legacy'] == 'copy'
    assert not vault.values and path.read_bytes() == before
    assert migrate(client, 'cleanup', name, confirm=True).status_code == 409
    result = migrate(client, 'copy', name)
    assert result.json['success'] and value not in result.text
    assert vault.values == {name: value} and path.read_bytes() == before
    client = setup_api(desktop=True, vault=vault)
    data = client.get(SETTINGS).json['data']['credentials'][name.lower()]
    assert data['source'] == 'vault' and data['legacy'] == 'verified'
    for flag in [None, False, 1, 'true']:
        assert migrate(client, 'cleanup', name, confirm=flag).status_code == 400
        assert path.read_bytes() == before
    assert migrate(client, 'cleanup', name, confirm=True).json['success']
    assert path.read_bytes() == prefix + suffix and vault.values == {name: value}
    assert os.environ[name] == value
    assert client.get(SETTINGS).json['data']['credentials'][name.lower()]['legacy'] == 'none'


@pytest.mark.parametrize('fault', ['file_changed', 'vault_changed', 'missing', 'duplicate', 'read', 'verify'])
def test_legacy_cleanup_is_fail_closed(fault, setup_api, profile, monkeypatch):
    value = disposable_key()
    path = profile / '.env'
    path.write_text(f'{MAIN}={value}\n')
    monkeypatch.setenv(MAIN, value)
    vault = MemoryVault()
    client = setup_api(desktop=True, vault=vault)
    if fault == 'verify':
        vault.fail = 'verify'
        assert migrate(client, 'copy', MAIN).status_code == 409
        assert value in path.read_text()
    else:
        assert migrate(client, 'copy', MAIN).json['success']
    if fault == 'file_changed':
        path.write_text(f'{MAIN}={disposable_key()}\n')
    elif fault == 'vault_changed':
        vault.values[MAIN] = disposable_key()
    elif fault == 'missing':
        vault.values.clear()
    elif fault == 'duplicate':
        path.write_text(f'{MAIN}={disposable_key()}\n{MAIN}={value}\n')
    elif fault == 'read':
        vault.fail = 'read'
    before = path.read_bytes()
    response = migrate(client, 'cleanup', MAIN, confirm=True)
    assert response.status_code == 409 and value not in response.text
    assert path.read_bytes() == before


def test_copy_cannot_replace_newer_vault_key_or_copy_arbitrary_fields(setup_api, profile):
    path = profile / '.env'
    before = f'{MAIN}={disposable_key()}\nOTHER={disposable_key()}\n'.encode()
    path.write_bytes(before)
    newer = disposable_key()
    vault = MemoryVault(LLM_API_KEY=newer)
    client = setup_api(desktop=True, vault=vault)
    assert client.get(SETTINGS).json['data']['credentials']['llm_api_key']['legacy'] == 'conflict'
    assert migrate(client, 'copy', MAIN).status_code == 409
    assert migrate(client, 'copy', 'OTHER').status_code == 400
    assert migrate(client, 'cleanup', 'OTHER', confirm=True).status_code == 400
    assert vault.values == {MAIN: newer} and path.read_bytes() == before


@pytest.mark.parametrize('suffix', ['OTHER=${LLM_API_KEY}', 'OTHER=${llm_api_key}', "BAD='unfinished"])
def test_referenced_or_malformed_env_is_preserved(setup_api, profile, suffix):
    value = disposable_key()
    path = profile / '.env'
    original = f'{MAIN}={value}\n{suffix}\n'.encode()
    path.write_bytes(original)
    vault = MemoryVault(LLM_API_KEY=value)
    client = setup_api(desktop=True, vault=vault)
    assert migrate(client, 'cleanup', MAIN, confirm=True).status_code == 409
    assert path.read_bytes() == original


def test_cleanup_keeps_concurrent_changes_and_removes_stage(setup_api, profile, monkeypatch):
    value = disposable_key()
    path = profile / '.env'
    path.write_bytes(f'{MAIN}={value}\n'.encode())
    vault = MemoryVault(LLM_API_KEY=value)
    client = setup_api(desktop=True, vault=vault)
    updated = path.read_bytes() + b'ADDED=1\n'
    before = set(profile.iterdir())

    def change_during_verification(name):
        path.write_bytes(updated)
        return value

    monkeypatch.setattr(vault, 'read', change_during_verification)
    assert migrate(client, 'cleanup', MAIN, confirm=True).status_code == 409
    assert path.read_bytes() == updated and set(profile.iterdir()) == before


def test_legacy_with_bom_is_usable_on_startup(profile):
    value = disposable_key()
    (profile / '.env').write_bytes(f'\ufeff{MAIN}={value}\r\n'.encode())
    result = subprocess.run([sys.executable, '-B', '-c', '''
from app.config import Config
from pathlib import Path
assert Config.LLM_API_KEY == (Path(Config.DATA_DIR) / '.env').read_text(encoding='utf-8-sig').strip().split('=')[1]
'''], capture_output=True, cwd=Path(__file__).resolve().parents[1], timeout=25)
    assert result.returncode == 0


def test_win32_buffer_roundtrip_and_free(profile, monkeypatch):
    import ctypes as ct
    from app.model_credentials import WindowsVault, _Credential, MAX_BLOB

    class WinApi:
        freed = 0
        error = 1168
        blob = None

        def CredWriteW(self, ptr, flags):
            cred = ct.cast(ptr, ct.POINTER(_Credential)).contents
            assert cred.Type == 1 and cred.Persist == 2 and flags == 0
            assert cred.TargetName == vault.target(MAIN)
            self.blob = ct.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return True

        def CredReadW(self, target, kind, flags, out):
            assert kind == 1 and flags == 0 and target == vault.target(MAIN)
            if self.blob is None:
                return False
            self.buf = ct.create_string_buffer(self.blob)
            self.result = _Credential(CredentialBlob=ct.addressof(self.buf), CredentialBlobSize=len(self.blob))
            ct.cast(out, ct.POINTER(ct.POINTER(_Credential)))[0] = ct.pointer(self.result)
            return True

        def CredFree(self, ptr):
            self.freed += 1

    vault = WindowsVault(profile)
    vault.api = WinApi()
    monkeypatch.setattr(ct, 'get_last_error', lambda: vault.api.error, raising=False)
    assert vault.read(MAIN) is None
    vault.api.error = 5
    with pytest.raises(OSError):
        vault.read(MAIN)
    value = '测试' + disposable_key()
    vault.write(MAIN, value)
    assert vault.api.blob == value.encode('utf-16-le')
    assert vault.read(MAIN) == value
    with pytest.raises(ValueError):
        vault.write(MAIN, value * MAX_BLOB)
    vault.api.blob = b'\x00'
    with pytest.raises(ValueError):
        vault.read(MAIN)
    assert vault.api.freed == 2


def test_packaged_smoke_scenario_offline_with_memory_vault(profile, setup_api, monkeypatch):
    from contextlib import contextmanager
    from urllib.error import HTTPError
    from dotenv import load_dotenv
    from app import writing_store
    monkeypatch.setattr(writing_store, 'current', None)
    writing_store.configure(profile / 'uploads', 'sqlite')
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts/windows'))
    import check_credentials
    vault = MemoryVault()
    old = {name: disposable_key() for name in (MAIN, BOOST)}
    new = {name: disposable_key() for name in (MAIN, BOOST)}

    @contextmanager
    def desktop(engine, data):
        for name in old:
            os.environ[name] = ''
        load_dotenv(data / '.env', override=True)
        client = setup_api(desktop=True, vault=vault)

        def api(path, body=None):
            response = client.get(path) if body is None else client.post(path, json=body)
            if response.status_code >= 400:
                raise HTTPError(path, response.status_code, 'error', {}, None)
            return response.json
        yield api

    check_credentials.exercise(None, profile, desktop, vault, old, new)
    assert vault.values == new


def test_home_settings_controls_with_local_api(profile, setup_api, monkeypatch):
    """Use the compiled Vue drawer and real Axios requests to a settings-only loopback app."""
    import shutil
    from threading import Thread
    from werkzeug.serving import make_server
    frontend = Path(__file__).resolve().parents[2] / 'frontend'
    if not shutil.which('node') or not (frontend / 'node_modules/vite').is_dir():
        pytest.skip('Needs frontend dependencies')
    key = disposable_key()
    monkeypatch.setenv(MAIN, key)
    path = profile / '.env'
    path.write_text(f'{MAIN}={key}\n')
    vault = MemoryVault()
    app = setup_api(desktop=True, vault=vault).application
    script = r'''
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'node:path'
import { createRenderer, createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { routerKey } from 'vue-router'
import assert from 'node:assert/strict'
const vite = await createServer({ configFile:false, envDir:false, cacheDir:process.env.CACHE,
  plugins:[vue()], resolve:{alias:{'@':resolve('src'), '@locales':resolve('../locales')}},
  optimizeDeps:{noDiscovery:true}, appType:'custom',
  server:{middlewareMode:true, hmr:false, ws:false, watch:null} })
try {
  Object.defineProperty(globalThis, 'localStorage', {value:{getItem:()=> 'zh'}})
  const { default: service } = await vite.ssrLoadModule('/src/api/index.js')
  Object.assign(service.defaults, {baseURL:process.env.LOOPBACK, proxy:false})
  const { default: home } = await vite.ssrLoadModule('/src/views/Home.vue')
  const { default: i18n } = await vite.ssrLoadModule('/src/i18n/index.js')
  const noop = () => {}
  const host = createRenderer({insert:noop, remove:noop, createComment:()=>({})})
  let page
  const app = host.createApp({setup() {
    page = home.setup({}, {expose:noop})
    return () => null
  }})
  // Only the settings client inherits the loopback transport. Do not check model status.
  service.defaults.adapter = async () => { throw new Error('Offline') }
  app.provide(Symbol.for('v-scx'), {}).provide(routerKey, {}).use(i18n).mount({})
  const render = () => renderToString(createSSRApp({...home, setup:()=>page}).use(i18n))
  await page.openSettings()
  const html = await render()
  assert.ok(html.includes('复制到 Windows 并验证'))
  assert.equal(html.split('type="password"').length, 3)
  assert.equal(page.form.value.llm_api_key, '')
  page.form.value.llm_model_name = 'unsaved'
  await page.changeCredential('llm_api_key', false)
  assert.equal(page.form.value.llm_model_name, 'unsaved')
  assert.ok((await render()).includes('清理 .env 明文副本'))
  page.confirmCleanup(page.credentialSlots.value[0])
  assert.equal(page.confirmDialog.value.open, true)
  assert.ok(page.confirmDialog.value.message.includes('主模型'))
  await page.confirmDialog.value.onConfirm()
  assert.equal(page.credentials.value.llm_api_key.legacy, 'none')
  i18n.global.locale.value = 'en'
  assert.ok((await render()).includes('Windows Credential Manager'))
  app.unmount()
} finally { await vite.close() }
'''
    with make_server('127.0.0.1', 0, app) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            env = dict(os.environ, LOOPBACK=f'http://127.0.0.1:{server.server_port}', CACHE=str(profile / 'cache'))
            env.pop(MAIN, None)
            result = subprocess.run(['node', '--input-type=module'], input=script, cwd=frontend,
                                    env=env, text=True, encoding='utf-8', capture_output=True, timeout=40)
        finally:
            server.shutdown()
            worker.join()
    assert key not in result.stdout + result.stderr
    assert result.returncode == 0, result.stderr[:600] + result.stderr[-900:]
    assert vault.values == {MAIN: key} and not path.read_bytes()


def test_smoke_cleanup_refuses_unexpected_values_and_checks_deletion(profile, monkeypatch):
    from unittest.mock import Mock
    from app.model_credentials import WindowsVault
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts/windows'))
    import check_credentials
    vault = WindowsVault(profile)
    vault.api = Mock()
    old = {k: disposable_key() for k in (MAIN, BOOST)}
    new = {k: disposable_key() for k in (MAIN, BOOST)}
    # An unexpected value must never be deleted, even if the other slot can be cleaned.
    vault.read = Mock(side_effect=[disposable_key(), new[BOOST], None])
    vault.api.CredDeleteW.return_value = True
    with pytest.raises(RuntimeError, match='disposable credential'):
        check_credentials.remove_test_keys(vault, old, new)
    vault.api.CredDeleteW.assert_called_once_with(vault.target(BOOST), 1, 0)
    assert vault.read.call_count == 3
    vault.read = Mock(side_effect=[old[MAIN], old[MAIN], None])
    with pytest.raises(RuntimeError, match='disposable credential'):
        check_credentials.remove_test_keys(vault, old, new)


def test_settings_logs_and_home_connection_error_are_redacted(profile):
    script = '''
from pathlib import Path
import logging, os, secrets
from app import create_app
from app.api import system
from app.config import Config
from app.model_credentials import KEYS
app = create_app()
client = app.test_client()
keys = {name.lower(): secrets.token_urlsafe(32) for name in KEYS}
marker = secrets.token_urlsafe(24)
assert client.post('/api/settings', json={**keys, 'unknown':marker}).json['success']
def fail(**kwargs):
    raise RuntimeError(kwargs['api_key'])
system.OpenAI = fail
status = client.get('/api/system/status')
assert status.json['data']['llm_api']['label'] == 'disconnected'
logging.shutdown()
output = status.data + b''.join(p.read_bytes() for p in Path(os.environ['FATELOOM_LOG_DIR']).glob('*.log'))
assert not any(v.encode() in output for v in (*keys.values(), marker))
'''
    result = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True,
                            cwd=Path(__file__).resolve().parents[1], timeout=25)
    assert result.returncode == 0, result.stderr[-260:]


def test_desktop_fails_closed_on_non_windows(profile):
    if sys.platform == 'win32':
        pytest.skip('Only tests missing platform support')
    env = dict(os.environ, FATELOOM_WINDOW_SERVER='1')
    (profile / '.env').write_text(f'{MAIN}={disposable_key()}\nFATELOOM_WINDOW_SERVER=0\n')
    result = subprocess.run([sys.executable, '-B', '-c', '''
import os
from app.config import Config, credentials
assert credentials.desktop
assert credentials.status()['llm_api_key']['source'] == 'vault_error'
assert not Config.LLM_API_KEY and not os.environ['LLM_API_KEY']
assert 'FATELOOM_WINDOW_SERVER' not in os.environ
'''], env=env, capture_output=True, cwd=Path(__file__).resolve().parents[1], timeout=25)
    assert result.returncode == 0
