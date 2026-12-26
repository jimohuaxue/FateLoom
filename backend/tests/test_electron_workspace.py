"""Keep the real-window test independent of authors' data."""
import json
from pathlib import Path
import sys
import pytest


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts/windows'))
    import test_workspace
    return test_workspace


def test_shared_seed_and_existing_profile_guard(workspace, tmp_path):
    import sqlite3
    data = tmp_path / '临时写作库'
    workspace.seed(Path(__file__).resolve().parents[2], data, sys.executable)
    with sqlite3.connect(data / 'uploads/fateloom.sqlite3') as db:
        records = db.execute("SELECT payload FROM fl_documents WHERE kind='chapter'").fetchall()
    assert len(records) == 1
    chapter = json.loads(records[0][0])
    assert '南岸' in chapter['draft_text'] and len(chapter['draft_text']) >= 10000
    with pytest.raises(FileExistsError):
        workspace.seed(Path(__file__).resolve().parents[2], data, sys.executable)


def test_instrument_only_a_disposable_copy(workspace, tmp_path):
    engine = tmp_path / 'engine'
    (engine / 'frontend/dist').mkdir(parents=True)
    (engine / 'backend').mkdir()
    entry = engine / 'backend/window_server.py'
    orig = Path(__file__).resolve().parents[1] / 'window_server.py'
    entry.write_bytes(orig.read_bytes())
    page = engine / 'frontend/dist/index.html'
    page.write_text('<body><div id="app"></div></body>')
    workspace.instrument(engine)
    assert 'workspace_check.js' in page.read_text()
    assert 'workspace_check.js' not in orig.read_text()
    assert (engine / 'backend/interruption_fixture.py').is_file()
    assert (engine / 'frontend/dist/interruption_check.js').is_file()
    assert 'interruption_fixture' not in orig.read_text()
    assert 'OfflinePreview' in entry.read_text(encoding='utf-8')
    assert 'OfflinePreview' not in orig.read_text()
    check = (engine / 'frontend/dist/workspace_check.js').read_text(encoding='utf-8')
    assert 'setSelectionRange' in check and '/continuity' in check
    compile(entry.read_text(encoding='utf-8'), str(entry), 'exec')
    assert 'window_only' in entry.read_text(encoding='utf-8')
    with pytest.raises(ValueError):
        workspace.instrument(engine)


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