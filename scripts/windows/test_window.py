"""Real API smoke test. Run with the app's own interpreter before distribution."""
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from contextlib import contextmanager


@contextmanager
def desktop(root, folder):
    python = root / 'runtime/python.exe'
    process = subprocess.Popen([str(python if sys.platform == 'win32' and python.exists() else sys.executable), '-I', '-B', '-X', 'utf8', '-u',
                                str(root / 'backend/window_server.py')],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               cwd=folder, env=dict(os.environ, FATELOOM_DATA_DIR=str(folder)),
                               encoding='utf-8')
    try:
        nonce = secrets.token_hex(32)
        process.stdin.write(nonce + '\n'); process.stdin.flush()
        line = process.stdout.readline().strip()
        assert line.startswith('READY '), line
        url = 'http://127.0.0.1:' + str(int(line.split()[1]))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def call(path, obj=None, raw=False, signed=True):
            headers = {'X-FateLoom-Window': nonce} if signed else {}
            data = None
            if isinstance(obj, dict):
                data = json.dumps(obj).encode(); headers['Content-Type'] = 'application/json'
            if isinstance(obj, bytes):
                data = obj; headers['Content-Type'] = 'multipart/form-data; boundary=loomtest'
            req = urllib.request.Request(url + path, headers=headers, data=data)
            with opener.open(req, timeout=10) as response:
                body = response.read()
                return body if raw else json.loads(body)
        yield call
    finally:
        process.stdin.close()
        try:
            rc = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(); raise
        assert rc == 0, rc


def main(root):
    with tempfile.TemporaryDirectory(prefix='FateLoom 织命录 ') as folder:
        with desktop(root, folder) as api:
            assert api('/health')['status']=='ok'
            try:
                api('/api/settings',signed=False)
            except urllib.error.HTTPError as error:
                assert error.code == 403
            else:
                raise AssertionError('unapproved requests must not read settings')
            html=api('/',raw=True)
            assert b'FateLoom' in html and b'assets/' in html and b'fonts.googleapis' not in html
            assert not api('/api/settings')['data']['has_llm_key']
            assert api('/api/settings')['data']['storage_engine'] == 'sqlite'
            assert api('/api/settings',{'llm_model_name':'local-test-model'})['success']
            doc=api('/api/novel/project',{'name':'星港来信','genre':'科幻','core_hook':'夜航船'})['data']
            route='/api/novel/project/'+doc['project_id']
            upload='--loomtest\r\nContent-Disposition: form-data; name="files"; filename="海港.txt"\r\nContent-Type: text/plain\r\n\r\n一艘帆船从海平面升起。\r\n--loomtest--\r\n'
            saved=api(route+'/upload',upload.encode('utf-8'))['data']
            assert saved['files'][0]['filename']=='海港.txt' and saved['total_text_length']>10
            assert api('/novel/'+doc['project_id'],raw=True)==html
            print('Desktop server, assets, access control, settings, Chinese project and import OK',flush=True)
        with desktop(root, folder) as api:
            assert api(route)['data']['name']=='星港来信'
            assert api('/api/settings')['data']['llm_model_name']=='local-test-model'
            assert api('/api/novel/project/list')['count']==1
            assert (Path(folder) / 'uploads/fateloom.sqlite3').is_file()
            assert not list(Path(folder).rglob('novel_project.json'))
            print('Relaunch, persistence and shutdown OK',flush=True)

        # Exercise the exact offline tool which is shipped next to window_server.py.
        from zipfile import ZipFile
        base = Path(folder)
        archive, restored = base / '写作备份.zip', base / '已恢复'
        python = root / 'runtime/python.exe' if sys.platform == 'win32' else sys.executable
        command = [str(python), '-I', '-B', '-X', 'utf8', str(root / 'backend/library.py')]
        env = dict(os.environ, FATELOOM_DATA_DIR=folder, FATELOOM_LOG_DIR=str(base / 'logs'),
                   FATELOOM_UPLOAD_FOLDER=str(base / 'uploads'), TIMELINE_DATABASE_URL='none')
        for args in (['backup', archive], ['verify', archive], ['restore', archive, restored, '--to', 'sqlite']):
            subprocess.run(command + args, cwd=folder, env=env, check=True, timeout=40)
        with ZipFile(archive) as z:
            assert not any('.env' in name or 'fateloom.sqlite3' in name for name in z.namelist())
        import sqlite3
        conn = sqlite3.connect(restored / 'fateloom.sqlite3')
        try:
            assert conn.execute('pragma integrity_check').fetchone() == ('ok',)
            assert json.loads(conn.execute("SELECT payload FROM fl_documents WHERE kind='project'").fetchone()[0])['name'] == '星港来信'
        finally:
            conn.close()
        assert next(restored.rglob('files/*.txt')).read_text(encoding='utf-8') == '一艘帆船从海平面升起。'
        print('Offline backup, verify, restore, SQLite and original attachment OK', flush=True)


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[2])
