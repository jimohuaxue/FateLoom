"""Native Windows comparison on disposable profiles, using copies of packaged apps."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
PROFILES = {'Electron': 'FateLoom', 'WebView2': 'FateLoom-WebView2-Experimental'}


def isolated_env(data):
    return dict(os.environ, FATELOOM_DATA_DIR=str(data), FATELOOM_LOG_DIR=str(data / 'logs'),
                FATELOOM_UPLOAD_FOLDER=str(data / 'uploads'), FATELOOM_STORAGE='sqlite',
                LOCAL_GRAPH_DIR='', TIMELINE_DATABASE_URL='none', FATELOOM_DATABASE_URL='',
                LLM_API_KEY='', LLM_BOOST_API_KEY='', FLASK_DEBUG='false')


def seed(engine, data, python):
    data.mkdir(parents=True, exist_ok=False)
    (data / '.env').touch()
    subprocess.run([python, '-I', '-B', '-X', 'utf8', '-c', """
import sys
sys.path.insert(0, sys.argv[1])
from app import create_app
from app.models import ChapterManager, NovelProjectManager
create_app()
book = NovelProjectManager.create_project('渡口来信')
chapter = ChapterManager.create_chapter(book['project_id'], 1)
body = '南岸的渡船在薄暮里靠岸。窗边有一封信。' * 600
chapter.update(title='潮声', draft_text=body, word_count=len(body), status='completed')
ChapterManager.save_chapter(chapter)
book['chapters'] = [chapter['chapter_id']]
NovelProjectManager.save_project(book)
""", str(engine / 'backend')], env=isolated_env(data), cwd=data, check=True, timeout=60)


def aggregate(processes, shell):
    names = [name.lower() for name, size in processes]
    renderer = 'msedgewebview2.exe' if shell == 'WebView2' else 'fateloom.exe'
    if names.count('python.exe') != 1 or names.count(renderer) < 2:
        raise RuntimeError(f'Incomplete {shell} process tree: {names}')
    return dict(processes=len(names), private_bytes=sum(b for _, b in processes),
                python_bytes=sum(b for name, b in processes if name.lower() == 'python.exe'))


def instrument(engine):
    """Add a same-origin observer in disposable copies, inside the normal window guard."""
    dist = engine / 'frontend/dist'
    page = dist / 'index.html'
    entry = engine / 'backend/window_server.py'
    html = page.read_text(encoding='utf-8')
    source = entry.read_text(encoding='utf-8')
    hook = '    app = create_app()'
    if source.count(hook) != 1 or html.count('</body>') != 1 or 'workspace_check.js' in html:
        raise ValueError('Unexpected desktop stage')
    shutil.copyfile(HERE / 'workspace_check.js', dist / 'workspace_check.js')
    page.write_text(html.replace('</body>', '<script defer src="/workspace_check.js"></script></body>'), encoding='utf-8')
    observer = """
    from flask import request
    import json, time
    @app.post('/__workspace_check')
    def record_phase():
        phase = request.get_json()['phase']
        if phase not in ('home', 'editor', 'writing', 'done', 'failed'):
            return {}, 400
        report = Path(os.environ['FL_REPORT'])
        tmp = report / (phase + '.part')
        tmp.write_text(json.dumps(request.get_json()), encoding='utf-8')
        tmp.replace(report / phase)
        if phase in ('home', 'writing'):
            for _ in range(600):
                if (report / (phase + '.resume')).exists():
                    break
                time.sleep(.05)
        return {'round': int(os.environ['FL_ROUND'])}
"""
    entry.write_text(source.replace(hook, hook + observer), encoding='utf-8')


def summary(rows):
    if [row['round'] for row in rows] != list(range(4)):
        raise ValueError('One first run and three restarts required')
    def memory(phase):
        return round(statistics.median(row[phase]['private_bytes'] for row in rows) / 1048576, 1)
    return dict(first_ms=rows[0]['ready_ms'],
                reopen_ms=statistics.median(row['ready_ms'] for row in rows[1:]),
                home_mib=memory('home'), writing_mib=memory('writing'))


def windows(pid, close=False):
    from ctypes import wintypes as win
    user = ctypes.WinDLL('user32')
    callback = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    user.EnumWindows.argtypes = [callback, win.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [win.HWND, ctypes.POINTER(win.DWORD)]
    user.IsWindowVisible.argtypes = [win.HWND]
    user.GetWindowTextW.argtypes = [win.HWND, win.LPWSTR, ctypes.c_int]
    user.PostMessageW.argtypes = [win.HWND, win.UINT, win.WPARAM, win.LPARAM]
    titles = []

    @callback
    def visit(hwnd, _):
        owner = win.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(160)
            user.GetWindowTextW(hwnd, title, len(title))
            titles.append(title.value)
            if close:
                user.PostMessageW(hwnd, 0x10, 0, 0)
        return True
    user.EnumWindows(visit, 0)
    return titles


def measure(shell, process, observed):
    import psutil
    root = psutil.Process(process.pid)
    snapshots = []
    time.sleep(2)
    for _ in range(5):
        processes = []
        for proc in [root, *root.children(recursive=True)]:
            try:
                processes.append((proc.name(), proc.memory_info().private))
                if proc.pid != process.pid:
                    observed.add(proc)
            except psutil.NoSuchProcess:
                continue
        snapshots.append(aggregate(processes, shell))
        time.sleep(.25)
    return sorted(snapshots, key=lambda row: row['private_bytes'])[2]


def launch(shell, folder, data, report, index):
    import psutil
    report.mkdir()
    row = dict(round=index)
    env = dict(isolated_env(data), FL_REPORT=str(report), FL_ROUND=str(index))
    observed = set()
    start = time.perf_counter()
    proc = subprocess.Popen([str(folder / 'FateLoom.exe')], cwd=folder, env=env)
    try:
        for phase in ['home', 'editor', 'writing', 'done']:
            deadline = time.monotonic() + 70
            while not (report / phase).is_file():
                if (report / 'failed').is_file():
                    raise RuntimeError((report / 'failed').read_text(encoding='utf-8'))
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f'{shell} failed before {phase}: {proc.poll()}, {windows(proc.pid)}')
                time.sleep(.025)
            if phase == 'home':
                row['ready_ms'] = round((time.perf_counter() - start) * 1000)
                row['browser'] = json.loads((report / phase).read_text(encoding='utf-8'))['browser']
                if not windows(proc.pid):
                    raise RuntimeError('No visible desktop window')
            if phase in ('home', 'writing'):
                row[phase] = measure(shell, proc, observed)
                (report / (phase + '.resume')).touch()
        print(shell, index, 'SQLite and logo, settings, draft, version, saved text, TXT and Markdown verified', flush=True)
    finally:
        if proc.poll() is None:
            windows(proc.pid, close=True)
            try:
                proc.wait(timeout=25)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
                raise
    if proc.returncode:
        raise RuntimeError(f'Unexpected exit {proc.returncode}')
    _, alive = psutil.wait_procs(observed, timeout=12)
    if alive:
        raise RuntimeError(f'Residual app children: {alive}')
    print(shell, 'clean exit', json.dumps(row), flush=True)
    return row


def main():
    if os.name != 'nt':
        raise SystemExit('Run on a disposable Windows account')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('electron', type=Path)
    parser.add_argument('webview', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    target = args.target.resolve()
    target.mkdir(exist_ok=False)
    buf = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 28, None, 0, buf) != 0:
        raise RuntimeError('Cannot resolve Windows user profile')
    local = Path(buf.value).resolve()
    if local != Path(os.environ['LOCALAPPDATA']).resolve():
        raise RuntimeError('Local application data paths differ')
    profiles = {k: local / v for k, v in PROFILES.items()}
    if any(os.path.lexists(p) for p in profiles.values()):
        raise FileExistsError('Refusing existing profiles. Use a disposable Windows account.')
    report = dict(runs={k: [] for k in PROFILES}, summary={})
    for name, source in [('Electron', args.electron), ('WebView2', args.webview)]:
        folder = target / name
        shutil.copytree(source, folder)
        engine = folder / 'resources/engine'
        instrument(engine)
    engine = target / 'Electron/resources/engine'
    seed(engine, target / 'seed', engine / 'runtime/python.exe')
    for data in profiles.values():
        shutil.copytree(target / 'seed', data)
    for i in range(4):
        for shell in list(PROFILES)[::1 if i % 2 == 0 else -1]:
            record = launch(shell, target / shell, profiles[shell], target / f'{shell}-{i}', i)
            report['runs'][shell].append(record)
    report['summary'] = {name: summary(rows) for name, rows in report['runs'].items()}
    (target / 'comparison.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report['summary'], indent=2))


if __name__ == '__main__':
    main()
