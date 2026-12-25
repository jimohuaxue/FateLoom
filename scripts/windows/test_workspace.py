"""Launch a disposable copy of the packaged Electron GUI twice on a clean Windows runner."""
import argparse
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent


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
    import json
    @app.post('/__workspace_check')
    def record_phase():
        phase = request.get_json()['phase']
        if phase not in ('home', 'editor', 'writing', 'done', 'failed'):
            return {}, 400
        report = Path(os.environ['FL_REPORT'])
        tmp = report / (phase + '.part')
        tmp.write_text(json.dumps(request.get_json()), encoding='utf-8')
        tmp.replace(report / phase)
        return {'round': int(os.environ['FL_ROUND'])}
"""
    entry.write_text(source.replace(hook, hook + observer), encoding='utf-8')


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


def launch(folder, data, report, index):
    report.mkdir()
    env = dict(isolated_env(data), LOCALAPPDATA=str(data.parent),
               FL_REPORT=str(report), FL_ROUND=str(index))
    proc = subprocess.Popen([str(folder / 'FateLoom.exe')], cwd=folder, env=env)
    try:
        for phase in ['home', 'editor', 'writing', 'done']:
            deadline = time.monotonic() + 70
            while not (report / phase).is_file():
                if (report / 'failed').is_file():
                    raise RuntimeError((report / 'failed').read_text(encoding='utf-8'))
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f'Failed before {phase}: {proc.poll()}, {windows(proc.pid)}')
                time.sleep(.05)
            if not windows(proc.pid):
                raise RuntimeError('No visible Electron window')
        print('PASS Electron', index, 'SQLite, settings, draft, version, saved text, TXT and Markdown', flush=True)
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


def main():
    if os.name != 'nt':
        raise SystemExit('Run on a disposable Windows runner')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    source, target = args.source.resolve(), args.target.resolve()
    if target.is_relative_to(source):
        raise ValueError('Use a new directory outside the installation')
    target.mkdir(exist_ok=False)
    folder = target / 'App'
    shutil.copytree(source, folder)
    engine = folder / 'resources/engine'
    instrument(engine)
    data = target / 'Profile/FateLoom'
    seed(engine, data, engine / 'runtime/python.exe')
    for index in range(2):
        launch(folder, data, target / f'round-{index}', index)
    print('PASS Electron relaunch with persisted edits and clean window exit')


if __name__ == '__main__':
    main()
