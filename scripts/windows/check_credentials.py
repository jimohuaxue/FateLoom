"""Check Windows vault persistence, explicit migration and cleanup in a temporary profile."""
import argparse
from ctypes import wintypes as win
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import urllib.error


SETTINGS = '/api/settings'


def exercise(engine, data, desktop, vault, old, new):
    env_file = data / '.env'
    legacy = ''.join(f"{name}='{value}'\r\n" for name, value in old.items()).encode('ascii')
    env_file.write_bytes(legacy)

    def check_status(api, source, state):
        settings = api(SETTINGS)['data']
        assert settings['credentials']['desktop'] and settings['storage_engine'] == 'sqlite'
        assert settings['has_llm_key'] and settings['has_llm_boost_key']
        for name in old:
            field = name.lower()
            assert settings[field] == '****'
            assert settings['credentials'][field]['source'] == source
            assert settings['credentials'][field]['legacy'] == state
            assert old[name] not in json.dumps(settings) and new[name] not in json.dumps(settings)

    with desktop(engine, data) as api:
        check_status(api, 'env', 'copy')
        for name, value in old.items():
            assert vault.read(name) is None
            result = api(SETTINGS + '/credentials/copy', {'key': name.lower()})
            assert result['success'] and vault.read(name) == value
        assert env_file.read_bytes() == legacy
        check_status(api, 'vault', 'verified')

    with desktop(engine, data) as api:
        check_status(api, 'vault', 'verified')
        for name in old:
            request = {'key': name.lower()}
            try:
                api(SETTINGS + '/credentials/cleanup', request)
            except urllib.error.HTTPError as error:
                assert error.code == 400
                error.close()
            else:
                raise AssertionError('Unconfirmed cleanup succeeded')
            assert old[name].encode() in env_file.read_bytes()
            result = api(SETTINGS + '/credentials/cleanup', dict(request, confirm=True))
            assert result['success'] and old[name].encode() not in env_file.read_bytes()
        check_status(api, 'vault', 'none')
        result = api(SETTINGS, {name.lower(): value for name, value in new.items()})
        assert result['success']
        for name, value in new.items():
            assert vault.read(name) == value
        check_status(api, 'vault', 'none')

    with desktop(engine, data) as api:
        check_status(api, 'vault', 'none')
        for name, value in new.items():
            assert vault.read(name) == value
    for path in data.rglob('*'):
        if path.is_file():
            content = path.read_bytes()
            for value in (*old.values(), *new.values()):
                assert value.encode() not in content and value.encode('utf-16-le') not in content


def remove_test_keys(vault, old, new):
    delete = vault.api.CredDeleteW
    delete.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD)
    delete.restype = win.BOOL
    failed = []
    for name in old:
        try:
            current = vault.read(name)
            if current is None:
                continue
            if current not in (old[name], new[name]):
                raise RuntimeError('Unexpected credential, refusing to delete')
            if not delete(vault.target(name), 1, 0) or vault.read(name) is not None:
                raise RuntimeError('Credential cleanup failed')
        except Exception:
            failed.append(vault.target(name))
    if failed:
        raise RuntimeError('Check disposable credential targets ' + ', '.join(failed)) from None


def run(engine):
    # The host only starts this script with the exact packaged interpreter. No keys
    # are passed on the command line, and the smoke test never calls a provider.
    python = engine / 'runtime/python.exe'
    if sys.platform != 'win32' or not python.is_file():
        raise SystemExit('A Windows engine with runtime/python.exe is required')
    if not Path(sys.executable).samefile(python) or not sys.flags.isolated:
        subprocess.run([str(python), '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                        str(engine)], check=True, timeout=240)
        return
    if not __debug__:
        raise SystemExit('Smoke checks require assertions')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(engine / 'backend'))
    from test_window import desktop

    with tempfile.TemporaryDirectory(prefix='FateLoom 凭据 ' + secrets.token_hex(12) + ' ') as folder:
        data = Path(folder).resolve()
        (data / '.env').touch()
        for name in list(os.environ):
            if name.startswith(('LLM_', 'FATELOOM_', 'OPENAI_')):
                del os.environ[name]
        os.environ.update(FATELOOM_DATA_DIR=str(data), FATELOOM_LOG_DIR=str(data / 'logs'),
                          FATELOOM_UPLOAD_FOLDER=str(data / 'uploads'), FATELOOM_STORAGE='sqlite',
                          TIMELINE_DATABASE_URL='none', LOCAL_GRAPH_DIR='', FLASK_DEBUG='false')
        from app.model_credentials import KEYS, WindowsVault
        # Importing app opens a log. Release its Windows handle before spawning the server.
        logging.shutdown()
        vault = WindowsVault(data)
        old = {name: secrets.token_urlsafe(32) for name in KEYS}
        new = {name: secrets.token_urlsafe(32) for name in KEYS}
        if any(vault.read(name) is not None for name in KEYS):
            raise RuntimeError('Disposable credential target is already in use')
        try:
            exercise(engine, data, desktop, vault, old, new)
        finally:
            remove_test_keys(vault, old, new)
    print('Windows Credential Manager migration, rotation, reopen and cleanup OK', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', type=Path)
    run(parser.parse_args().engine.resolve())
