"""Upgrade a pinned release on a clean GitHub-hosted Windows runner only."""
import argparse
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from build_desktop import download
from release_assets import desktop_version, digest
from test_workspace import instrument, instrument_main, isolated_env, launch

BASE_VERSION = '0.1.0'
BASE_SHA256 = {
    'writing': '95f19d598034250f816743a750e194b4bc3179e29fb7bea90013c7e1174acfcf',
    'full': '04f5b7f76c7cc1bdc6963ae359ae195c06851eb875b71246e23bec997b651c50',
}
APP_IDS = {
    'writing': '{5A1FD958-806E-49ED-8A30-1C2A4E676D01}',
    'full': '{9D98B63D-85C4-4E26-8E8F-9284F8D19192}',
}


# The normal window guard applies. Keep the recovery draft separate from the saved text.
REOPEN_CHECK = """
(async () => {
  const signal = async phase => {
    const res = await fetch('/__workspace_check', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({phase})})
    if (!res.ok) throw Error()
  }
  const get = async route => {
    const res = await fetch('/api/novel/' + route, {cache:'no-store'})
    const payload = await res.json()
    if (!res.ok || !payload.success) throw Error()
    return payload.data
  }
  try {
    while (!document.querySelector('.hero-status-row')?.innerText.includes('SQLite') ||
           !document.querySelector('.hero-logo')?.naturalWidth) {
      await new Promise(resolve => setTimeout(resolve, 80))
    }
    await signal('home')
    const shelf = await get('project/list?summary=1')
    if (shelf.length !== 1 || shelf[0].name !== '渡口来信') throw Error()
    const book = await get('project/' + shelf[0].project_id)
    const path = 'chapter/' + book.chapters[0]
    const saved = await get(path)
    const draft = await get(path + '/draft')
    if (!saved.draft_text.endsWith('第二次校样。') || !draft.draft_text.endsWith('未采纳的暂存稿。') ||
        draft.base_updated_at !== saved.updated_at || (await get(path + '/versions')).count !== 2 ||
        book.files[0].filename !== '北岸 来信.txt') throw Error()
    await signal('done')
  } catch { await signal('failed') }
})()
"""


def reopen_gui(source, data, root):
    with tempfile.TemporaryDirectory(prefix='回读 ', dir=root) as temp:
        folder = Path(temp) / 'App'
        shutil.copytree(source, folder)
        instrument_main(folder / 'resources/app/main.cjs')
        instrument(folder / 'resources/engine', check_script=REOPEN_CHECK)
        launch(folder, data, Path(temp) / 'report', 4)


def baseline(edition, root):
    name = f'FateLoom-{edition.title()}-Windows-x64-Setup.exe'
    path = root / name
    download(f'https://github.com/jimohuaxue/FateLoom/releases/download/v{BASE_VERSION}/{name}',
             path, BASE_SHA256[edition])
    return path


def exercise_library(create):
    """Runs in the selected product's Python with only that engine on the import path."""
    from app import create_app
    from app.models import ChapterManager, NovelProjectManager

    client = create_app().test_client()
    original = '南岸的渡船在薄暮里靠岸。' * 32 + '原稿。'
    edited = original + '\n第一次校样。'
    saved = edited + '\n第二次校样。'
    pending = saved + '\n未采纳的暂存稿。'
    attachment = '潮声里的信。\r\n北岸，星期五。'.encode('utf-8')

    def request(method, path, **kwargs):
        response = client.open('/api/novel/' + path, method=method, **kwargs)
        assert response.status_code == 200 and response.json['success']
        return response.json['data']

    if create:
        book = NovelProjectManager.create_project('渡口来信')
        pid = book['project_id']
        chapter = ChapterManager.create_chapter(pid, 1)
        chapter.update(title='潮声', status='completed', draft_text=original, word_count=len(original))
        ChapterManager.save_chapter(chapter)
        book['chapters'] = [chapter['chapter_id']]
        NovelProjectManager.save_project(book)
        request('POST', f'project/{pid}/upload', data={'files': (io.BytesIO(attachment), '北岸 来信.txt')})
        route = 'chapter/' + chapter['chapter_id']
        for text in (edited, saved):
            chapter = request('PUT', route, json={'base_updated_at': chapter['updated_at'], 'draft_text': text})
        request('PUT', route + '/draft', json={'base_updated_at': chapter['updated_at'], 'title': '潮声',
                                               'summary': '', 'draft_text': pending})

    item, = request('GET', 'project/list?summary=1')
    pid = item['project_id']
    book = request('GET', 'project/' + pid)
    assert book['name'] == '渡口来信'
    file, = book['files']
    assert file['filename'] == '北岸 来信.txt'
    files = Path.cwd() / 'uploads/novel_projects' / pid / 'files'
    assert (files / file['saved_filename']).read_bytes() == attachment
    cid, = book['chapters']
    route = 'chapter/' + cid
    chapter = request('GET', route)
    assert chapter['draft_text'] == saved
    draft = request('GET', route + '/draft')
    assert draft['draft_text'] == pending and draft['base_updated_at'] == chapter['updated_at']
    versions = request('GET', route + '/versions')['versions']
    assert [ChapterManager.get_chapter_version(cid, v['version_id'])['draft_text']
            for v in versions] == [edited, original]


def probe(engine, data, *, create, python=None):
    if create:
        data.mkdir(parents=True, exist_ok=False)
        (data / '.env').touch()
    elif not (data / 'uploads/fateloom.sqlite3').is_file():
        raise RuntimeError('Missing library before reopen')
    result = subprocess.run([python or engine / 'runtime/python.exe', '-I', '-B', '-X', 'utf8', '-c',
                             'import sys; sys.path[:0] = sys.argv[1:3]; '
                             'from test_upgrade import exercise_library; exercise_library(sys.argv[3] == "create")',
                             engine / 'backend', Path(__file__).resolve().parent, 'create' if create else 'verify'],
                            cwd=data, env=isolated_env(data), timeout=120, capture_output=True)
    if result.returncode:
        raise RuntimeError(f'Bundled library probe failed (create={create}, exit={result.returncode})')


def snapshot(data):
    uploads = data / 'uploads'
    uri = (uploads / 'fateloom.sqlite3').as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise RuntimeError('Invalid SQLite library')
        records = db.execute('SELECT doc_key, kind, payload FROM fl_documents ORDER BY doc_key').fetchall()
    if not {'chapter', 'project', 'draft', 'version', 'materials'} <= {row[1] for row in records}:
        raise RuntimeError('Incomplete library')
    files = {p.relative_to(uploads): p.read_bytes() for p in uploads.glob('novel_projects/*/files/*')}
    if not files:
        raise RuntimeError('Missing attachment')
    return records, files


def verify(data, expected):
    records, files = snapshot(data)
    if records != expected[0]:
        raise RuntimeError('Changed library records')
    if files != expected[1]:
        raise RuntimeError('Changed attachment names or bytes')


def candidate(downloads, edition, version):
    if tuple(map(int, version.split('.'))) <= tuple(map(int, BASE_VERSION.split('.'))):
        raise ValueError('Upgrade requires a newer desktop version')
    stem = f'FateLoom-{version}-{edition.title()}-Windows-x64'
    files = tuple(downloads / (stem + suffix) for suffix in ('-Setup.exe', '-Portable.zip'))
    lines = (downloads / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()
    for path in files:
        if path.is_symlink() or not path.is_file() or lines.count(f'{digest(path)}  {path.name}') != 1:
            raise ValueError('Candidate checksum mismatch')
    return files


def runtime(folder, edition, version):
    if json.loads((folder / 'resources/app/package.json').read_text(encoding='utf-8'))['version'] != version:
        raise ValueError('Unexpected desktop version')
    oasis = folder / 'resources/engine/runtime/Lib/site-packages/oasis/__init__.py'
    if oasis.is_file() != (edition == 'full'):
        raise ValueError('Unexpected desktop edition')
    return {name: digest(folder / name) for name in (
        'FateLoom.exe', 'resources/app/main.cjs', 'resources/app/package.json',
        'resources/engine/runtime/python.exe', 'resources/engine/backend/window_server.py',
        'resources/engine/frontend/dist/index.html')}


def registration(edition):
    import winreg
    key = rf'Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_IDS[edition]}_is1'
    try:
        handle = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key)
    except FileNotFoundError:
        return None
    with handle:
        return (Path(winreg.QueryValueEx(handle, 'InstallLocation')[0]).resolve(),
                winreg.QueryValueEx(handle, 'DisplayVersion')[0])


def runner_temp():
    if (sys.platform != 'win32' or os.environ.get('GITHUB_ACTIONS') != 'true'
            or os.environ.get('FL_RUNNER_ENVIRONMENT') != 'github-hosted'
            or os.environ.get('RUNNER_OS') != 'Windows' or not os.environ.get('RUNNER_TEMP')):
        raise SystemExit('Requires a clean GitHub-hosted Windows runner')
    return Path(os.environ['RUNNER_TEMP']).resolve(strict=True)


def run_upgrade(edition, downloads, root):
    temp = runner_temp()
    if root.resolve().parent != temp or downloads.resolve() != temp / 'candidate' or any(root.iterdir()):
        raise RuntimeError('Expected a fresh runner directory and the downloaded workflow artifact')
    version = desktop_version()
    setup, archive = candidate(downloads, edition, version)
    installed = root / '安装 程序'
    data = root / '临时 作者/FateLoom'
    engine = installed / 'resources/engine'
    if any(registration(label) for label in APP_IDS) or installed.exists() or data.exists():
        raise RuntimeError('Refusing an existing installation or profile')
    old = baseline(edition, root)
    silent = ['/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART']

    def install(path, expected_version):
        print('Installing', edition, expected_version, flush=True)
        subprocess.run([path, *silent, '/CURRENTUSER', '/NOICONS', '/TASKS=', f'/DIR={installed}'],
                       cwd=root, timeout=900, check=True)
        if registration(edition) != (installed, expected_version):
            raise RuntimeError('Installer did not register the expected directory and version')
        return runtime(installed, edition, expected_version)

    install(old, BASE_VERSION)
    probe(engine, data, create=True)
    original = snapshot(data)
    probe(engine, data, create=False)
    reopen_gui(installed, data, root)
    verify(data, original)
    print('PASS baseline reopen with saved text, separate draft, two versions and attachment', flush=True)

    upgraded = install(setup, version)
    verify(data, original)
    probe(engine, data, create=False)
    reopen_gui(installed, data, root)
    verify(data, original)
    print('PASS in-place upgrade and library reopen', flush=True)

    uninstaller, = installed.glob('unins*.exe')
    subprocess.run([uninstaller, *silent], cwd=root, timeout=600, check=True)
    # Inno may finish deleting its own executable from a temporary child process.
    deadline = time.monotonic() + 60
    while uninstaller.exists() and time.monotonic() < deadline:
        time.sleep(.2)
    if (registration(edition) is not None or uninstaller.exists() or (installed / 'FateLoom.exe').exists()
            or (engine / 'runtime/python.exe').exists()):
        raise RuntimeError('Incomplete uninstall')
    verify(data, original)
    print('PASS uninstall removed the program and preserved all records and files', flush=True)

    portable = root / '免安装 版'
    with ZipFile(archive) as package:
        package.extractall(portable)
    folder = portable / 'FateLoom'
    if runtime(folder, edition, version) != upgraded:
        raise RuntimeError('Portable and installed runtime mismatch')
    probe(folder / 'resources/engine', data, create=False)
    reopen_gui(folder, data, root)
    verify(data, original)
    print('PASS portable runtime reopened the unchanged library after uninstall', flush=True)
    subprocess.run([sys.executable, Path(__file__).with_name('test_workspace.py'), folder, root / '窗口 测试'],
                   check=True, timeout=1200)


def main():
    temp_root = runner_temp()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('edition', choices=BASE_SHA256)
    parser.add_argument('downloads', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='升级 ', dir=temp_root) as temp:
        run_upgrade(args.edition, args.downloads.resolve(), Path(temp).resolve())


if __name__ == '__main__':
    main()
