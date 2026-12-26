"""Check clean and forced restarts with a disposable copy of the installed Electron GUI."""
import argparse
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import time


HERE = Path(__file__).resolve().parent
UI_PHASES = ('home', 'editor', 'writing', 'done', 'armed', 'recovered', 'failed')
FAILURES = {'failed', 'renderer-gone', 'startup-failed', 'uncaught', 'launch-rejected',
            'spawn-error', 'stdin-error', 'engine-exit-error'}
TRACE = set(UI_PHASES) | FAILURES | {
    'main', 'window', 'splash', 'spawn', 'nonce-read', 'app-created', 'engine-ready',
    'page-loaded', 'load-failed', 'unresponsive', 'engine-exit-ok',
    'closing', 'EPIPE', 'EBUSY', 'EPERM', 'EACCES', 'ENOENT',
    'ECONNRESET', 'ERR_STREAM_DESTROYED', 'TypeError', 'ReferenceError', 'RangeError',
}


def isolated_env(data):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('LLM_', 'OPENAI_', 'FATELOOM_', 'ELECTRON_'))
           and key not in ('NODE_OPTIONS', 'SECRET_KEY', 'GH_TOKEN', 'GITHUB_TOKEN')}
    return dict(env, FATELOOM_DATA_DIR=str(data), FATELOOM_LOG_DIR=str(data / 'logs'),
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
""", str(engine / 'backend')], env=isolated_env(data), cwd=data, check=True, timeout=60, capture_output=True)


def instrument_main(entry):
    """Only modify a temporary copy. Never persist arbitrary exception or event data."""
    source = entry.read_text(encoding='utf-8')
    probes = {
        'const packed =': """
function mark(phase, err) {
  fs.writeFileSync(path.join(process.env.FL_REPORT, phase), '')
  const code = err?.code || err?.name
  if (['EPIPE','EBUSY','EPERM','EACCES','ENOENT','ECONNRESET','ERR_STREAM_DESTROYED',
       'TypeError','ReferenceError','RangeError'].includes(code)) mark(code)
}
process.on('uncaughtExceptionMonitor', err => mark('uncaught', err))
mark('main')
const packed =""",
        'const wc=win.webContents': """const wc=win.webContents
  mark('window')
  wc.on('did-fail-load', () => mark('load-failed'))
  wc.on('render-process-gone', () => mark('renderer-gone'))
  win.on('unresponsive', () => mark('unresponsive'))""",
        '  win.show()': "  win.show(); mark('splash')",
        "  server.once('error',": """  server.once('spawn', () => mark('spawn'))
  server.once('exit', code => mark(code === 0 ? 'engine-exit-ok' : 'engine-exit-error'))
  server.once('error', err => mark('spawn-error', err))
  server.stdin.once('error', err => mark('stdin-error', err))
  server.once('error',""",
        '    origin=`http': "    mark('engine-ready')\n    origin=`http",
        "win.loadURL(origin+'/').catch": "win.loadURL(origin+'/').then(() => mark('page-loaded')).catch",
        'failed = true': "failed = true; mark('startup-failed')",
        'closing = true': "closing = true; mark('closing')",
        '.then(launch).catch(': ".then(launch).catch(e => { mark('launch-rejected', e); throw e }).catch(",
    }
    if 'FL_REPORT' in source or any(source.count(key) != 1 for key in probes):
        raise ValueError('Unexpected Electron entry point')
    for key, replacement in probes.items():
        source = source.replace(key, replacement)
    entry.write_text(source, encoding='utf-8')


def instrument(engine, *, check_script=None):
    """Add a same-origin observer in disposable copies, inside the normal window guard."""
    dist = engine / 'frontend/dist'
    page = dist / 'index.html'
    entry = engine / 'backend/window_server.py'
    html = page.read_text(encoding='utf-8')
    source = entry.read_text(encoding='utf-8')
    hook = '    app = create_app()'
    if source.count(hook) != 1 or html.count('</body>') != 1 or 'workspace_check.js' in html:
        raise ValueError('Unexpected desktop stage')
    if check_script is None:
        shutil.copyfile(HERE / 'interruption_fixture.py', entry.with_name('interruption_fixture.py'))
        shutil.copyfile(HERE / 'interruption_check.js', dist / 'interruption_check.js')
        shutil.copyfile(HERE / 'workspace_check.js', dist / 'workspace_check.js')
    else:
        (dist / 'workspace_check.js').write_text(check_script, encoding='utf-8')
    page.write_text(html.replace('</body>', '<script defer src="/workspace_check.js"></script></body>'), encoding='utf-8')
    observer = """
    from flask import request
    Path(os.environ['FL_REPORT'], 'app-created').touch()
    @app.post('/__workspace_check')
    def record_phase():
        phase = request.get_json()['phase']
        if phase not in UI_PHASES:
            return {}, 400
        report = Path(os.environ['FL_REPORT'])
        (report / phase).touch()
        return {'round': int(os.environ['FL_ROUND'])}

    @app.get('/__interruption')
    def interruption_counts():
        return state

    state = {}
    index = int(os.environ['FL_ROUND'])
    if index == 0:
        from app.api.novel import assistance
        from app.services import memory_suggestions
        class OfflinePreview:
            def __init__(self, **options):
                assert options.get('max_retries') == 0
            def chat_json(self, messages, **options):
                if '段数' in messages[-1]['content']:
                    return {'paragraphs':['南岸，渡船泊在夜色里。']}
                return {'suggestions':[{'kind':'location', 'character':'渡船', 'topic':'停泊处',
                                        'value':'南岸', 'quote':'南岸的渡船在薄暮里靠岸。'}]}
        assistance.LLMClient = memory_suggestions.LLMClient = OfflinePreview
    if index in (2, 3):
        from interruption_fixture import install
        state = install(app, first=index == 2)
"""
    handshake = '    nonce = read_nonce(sys.stdin.buffer)'
    if source.count(handshake) != 1:
        raise ValueError('Unexpected window handshake')
    source = source.replace(handshake, handshake + "\n    Path(os.environ['FL_REPORT'], 'nonce-read').touch()")
    entry.write_text(source.replace(hook, hook + observer.replace('UI_PHASES', repr(UI_PHASES))), encoding='utf-8')


def windows(pid, close=False):
    from ctypes import wintypes as win
    user = ctypes.WinDLL('user32')
    callback = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    user.EnumWindows.argtypes = [callback, win.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [win.HWND, ctypes.POINTER(win.DWORD)]
    user.IsWindowVisible.argtypes = [win.HWND]
    user.GetClassNameW.argtypes = [win.HWND, win.LPWSTR, ctypes.c_int]
    user.PostMessageW.argtypes = [win.HWND, win.UINT, win.WPARAM, win.LPARAM]
    kinds = []

    @callback
    def visit(hwnd, _):
        owner = win.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            name = ctypes.create_unicode_buffer(80)
            user.GetClassNameW(hwnd, name, len(name))
            kinds.append('dialog' if name.value == '#32770' else 'window')
            if close:
                user.PostMessageW(hwnd, 0x10, 0, 0)
        return True
    user.EnumWindows(visit, 0)
    return kinds


def launch(folder, data, report, index):
    report.mkdir()
    env = dict(isolated_env(data), LOCALAPPDATA=str(data.parent),
               FL_REPORT=str(report), FL_ROUND=str(index))
    start = time.monotonic()
    proc = subprocess.Popen([str(folder / 'FateLoom.exe')], cwd=folder, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        phases = {2: ['armed'], 3: ['recovered'], 4: ['home', 'done']}.get(
            index, ['home', 'editor', 'writing', 'done'])
        for phase in phases:
            deadline = time.monotonic() + 70
            while not (report / phase).is_file():
                visible = windows(proc.pid)
                if (any((report / name).is_file() for name in FAILURES) or 'dialog' in visible or proc.poll() is not None
                        or time.monotonic() > deadline):
                    raise RuntimeError(f'Failed before {phase}, exit={proc.poll()}, visible={visible}')
                time.sleep(.05)
            visible = windows(proc.pid)
            if 'window' not in visible or 'dialog' in visible:
                raise RuntimeError(f'Unexpected Electron windows after {phase}: {visible}')
        if index == 2:
            # Terminate only this isolated app tree. Closing the window would perform orderly shutdown.
            subprocess.run(['taskkill.exe', '/PID', str(proc.pid), '/T', '/F'], check=True, timeout=20)
            if proc.wait(timeout=15) == 0:
                raise RuntimeError('Expected a forced exit')
            print('PASS Electron forced exit during graph, characters (50%), config and regeneration', flush=True)
            return
    finally:
        try:
            if proc.poll() is None:
                windows(proc.pid, close=True)
                try:
                    proc.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
                    raise
        finally:
            markers = sorted((p for p in report.iterdir() if p.name in TRACE), key=lambda p: p.stat().st_mtime_ns)
            names = [p.name for p in markers]
            print(f'Electron round={index} elapsed={time.monotonic()-start:.1f}s exit={proc.poll()} phases=',
                  ' '.join(names), flush=True)
    if proc.returncode or 'engine-exit-ok' not in names or FAILURES.intersection(names):
        raise RuntimeError(f'Unclean Electron or engine exit, Electron={proc.returncode}')
    if index == 4:
        print('PASS Electron homepage and read-only upgrade checks', flush=True)
    elif index == 3:
        print('PASS Electron recovery: no automatic requests, four targeted retries, text, draft and history',
              flush=True)
    else:
        print('PASS Electron', index, 'SQLite, settings, draft, version, saved text, TXT, Markdown and continuity'
              + (', rewrite and undo' if index == 0 else '' ), flush=True)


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
    folder = target / '桌面 应用'
    shutil.copytree(source, folder)
    engine = folder / 'resources/engine'
    instrument_main(folder / 'resources/app/main.cjs')
    instrument(engine)
    data = target / '临时 作者/FateLoom'
    seed(engine, data, engine / 'runtime/python.exe')
    for index in range(2):
        launch(folder, data, target / f'round-{index}', index)
    print('PASS Electron relaunch with persisted edits and clean window exit')
    data = target / '临时 写作库' / 'FateLoom'
    data.mkdir(parents=True, exist_ok=False)
    (data / '.env').touch()
    for index in (2, 3):
        launch(folder, data, target / f'round-{index}', index)


if __name__ == '__main__':
    main()
