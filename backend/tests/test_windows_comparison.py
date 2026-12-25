"""The native comparison must isolate fixtures and count the entire process tree."""
import json
from pathlib import Path
import sys
import pytest


@pytest.fixture
def compare(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'spikes/webview2'))
    import compare_windows
    return compare_windows


def test_shared_seed_and_existing_profile_guard(compare, tmp_path):
    import sqlite3
    data = tmp_path / '临时写作库'
    compare.seed(Path(__file__).resolve().parents[2], data, sys.executable)
    with sqlite3.connect(data / 'uploads/fateloom.sqlite3') as db:
        records = db.execute("SELECT payload FROM fl_documents WHERE kind='chapter'").fetchall()
    assert len(records) == 1
    chapter = json.loads(records[0][0])
    assert '南岸' in chapter['draft_text'] and len(chapter['draft_text']) >= 10000
    with pytest.raises(FileExistsError):
        compare.seed(Path(__file__).resolve().parents[2], data, sys.executable)


def test_count_python_renderer_and_host_without_summing_shared_rss(compare):
    sample = compare.aggregate([('FateLoom.exe', 10), ('python.exe', 18),
                                ('msedgewebview2.exe', 64), ('msedgewebview2.exe', 48)], 'WebView2')
    assert sample == {'processes': 4, 'private_bytes': 140, 'python_bytes': 18}
    with pytest.raises(RuntimeError):
        compare.aggregate([('FateLoom.exe', 10), ('python.exe', 18)], 'WebView2')
    with pytest.raises(RuntimeError):
        compare.aggregate([('FateLoom.exe', 10), ('FateLoom.exe', 12)], 'Electron')


def test_instrument_only_a_disposable_copy(compare, tmp_path):
    engine = tmp_path / 'engine'
    (engine / 'frontend/dist').mkdir(parents=True)
    (engine / 'backend').mkdir()
    entry = engine / 'backend/window_server.py'
    orig = Path(__file__).resolve().parents[1] / 'window_server.py'
    entry.write_bytes(orig.read_bytes())
    page = engine / 'frontend/dist/index.html'
    page.write_text('<body><div id="app"></div></body>')
    compare.instrument(engine)
    assert 'workspace_check.js' in page.read_text()
    assert 'workspace_check.js' not in orig.read_text()
    compile(entry.read_text(encoding='utf-8'), str(entry), 'exec')
    assert 'window_only' in entry.read_text(encoding='utf-8')
    with pytest.raises(ValueError):
        compare.instrument(engine)


def test_comparison_reports_separate_first_launch_and_median(compare):
    rows = []
    for i, elapsed in enumerate([8300, 4100, 6000, 2800]):
        sample = {'private_bytes': (250+i*2) * 1048576}
        rows.append(dict(round=i, ready_ms=elapsed, home=sample, writing=sample))
    assert compare.summary(rows) == dict(first_ms=8300, reopen_ms=4100, home_mib=253, writing_mib=253)
    with pytest.raises(ValueError):
        compare.summary(rows[1:])


def test_framework_compiler_receives_output_options_before_source_files(tmp_path, monkeypatch):
    # The .NET Framework csc treats -out after a source as a new module.
    import importlib.util
    folder = Path(__file__).resolve().parents[2] / 'spikes/webview2'
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location('shell_builder', folder / 'build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    calls = []
    monkeypatch.setattr(builder.subprocess, 'run', lambda cmd, check: calls.append(list(map(str, cmd))))
    builder.compile_shell(tmp_path, None)
    compiles = [cmd for cmd in calls if any(arg.endswith('.cs') for arg in cmd)]
    assert len(compiles) == 2
    for cmd, main in zip(compiles, ('Checks.cs', 'Shell.cs')):
        sources = [i for i, arg in enumerate(cmd) if arg.endswith('.cs')]
        assert [Path(cmd[i]).name for i in sources] == ['WindowProtocol.cs', 'Engine.cs', main]
        assert any(arg.startswith('-out:') for arg in cmd[:sources[0]])
        assert all(arg.endswith('.cs') for arg in cmd[sources[0]:])


def test_native_window_handshake_with_redirected_utf8_stdin(monkeypatch):
    import io
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from window_server import read_nonce
    expected = b'abcdef01' * 8
    for prefix in [b'', b'\xef\xbb\xbf']:
        stream = io.BytesIO(prefix + expected + b'\r\nnext')
        assert read_nonce(stream) == expected and stream.read() == b'next'
    for invalid in (expected[:-1], expected + b'0', b'z' * 64, b'\xef\xbb\xbf' * 2 + expected):
        with pytest.raises(ValueError):
            read_nonce(io.BytesIO(invalid + b'\n'))
