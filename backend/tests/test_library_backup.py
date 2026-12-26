"""Exercise the standalone file backup without loading Flask, config or user data."""
import hashlib
import importlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'app' / 'library_backup.py'


@pytest.fixture
def backup(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    return importlib.import_module('library_backup')


@pytest.fixture
def uploads(tmp_path):
    folder = tmp_path / 'uploads'
    folder.mkdir()
    return folder


def test_empty_library(backup, uploads, tmp_path):
    archive = tmp_path / 'empty.zip'
    restored = tmp_path / 'restored'
    backup.create_backup(uploads, archive)
    expected = {'format': 'fateloom-library', 'version': 1, 'files': {}}
    with ZipFile(archive) as z:
        assert z.namelist() == ['manifest.json']
        assert json.loads(z.read('manifest.json')) == expected
    assert backup.verify_backup(archive) == expected
    backup.restore_backup(archive, restored)
    assert list(restored.iterdir()) == []


PROJECT = 'novel_projects/novel_a/novel_project.json'
CHAPTER = 'novel_chapters/ch_a/chapter.json'
RAW = 'novel_projects/novel_a/files/素材.pdf'
WRITING = {
    PROJECT: b'{"project_id":"novel_a","project_type":"novel"}',
    CHAPTER: b'{"chapter_id":"ch_a","project_id":"novel_a","chapter_number":1}',
    RAW: b'%PDF-\x00\xff',
    'novel_projects/novel_a/extracted_text.txt': '一片雪'.encode(),
    'novel_projects/novel_a/memory/longform/timeline_db.json': b'[{"event":"snow"}]',
    'novel_projects/novel_a/memory/checkpoints/manifest_ch_a.json': b'{}',
    'novel_projects/novel_a/memory/checkpoints/state_diff_ch_a.patch': b'+snow',
    'novel_projects/novel_a/memory/author_preferences.json': b'{}',
    'novel_projects/novel_a/style/controller/references/files/ref.txt': b'reference',
    'novel_chapters/ch_a/full_chapter.md': b'chapter',
    'novel_chapters/ch_a/versions/version_1.json': b'{"draft_text":"old"}',
    'novel_chapters/ch_a/drafts/scene.md': b'',
    'novel_chapters/ch_a/recovery-draft.json': b'{"draft_text":"new"}',
    'local_graphs/local_a.json': b'{"nodes":[]}',
    'task_states/task_a.json': b'{"status":"failed"}',
}


def populate(folder, files):
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def contents(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob('*') if p.is_file()}


def entry(data):
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def test_round_trip(backup, uploads, tmp_path):
    populate(uploads, WRITING)
    archive, restored = tmp_path / '副本.zip', tmp_path / 'new'
    backup.create_backup(uploads, archive)
    assert contents(uploads) == WRITING
    with ZipFile(archive) as z:
        assert sorted(z.namelist()) == sorted([*WRITING, 'manifest.json'])
        manifest = json.loads(z.read('manifest.json'))
        assert manifest['files'] == {name: entry(data) for name, data in WRITING.items()}
    assert backup.verify_backup(archive) == manifest
    backup.restore_backup(archive, restored)
    assert contents(restored) == WRITING


def test_excludes_databases_logs_config_and_temporary_files(backup, uploads, tmp_path):
    ignored = [
        '.env', 'fateloom.sqlite3', 'projects/p/project.json', 'config.json', 'logs/events.jsonl',
        'simulations/user.json', 'novel_projects/.library-v1.sqlite3',
        'novel_projects/novel_a/files/.env.local', 'novel_projects/novel_a/files/db.DB',
        'novel_projects/novel_a/files/settings.ini', 'novel_projects/novel_a/files/private.key',
        'novel_projects/novel_a/memory/credentials.json', 'novel_projects/novel_a/logs/debug.txt',
        'novel_chapters/ch_a/logs/agent_log.jsonl', 'novel_chapters/ch_a/logs/console_log.txt',
        'novel_chapters/ch_a/.chapter.json.saving.tmp', 'novel_chapters/ch_a/drafts/new.md~',
        'local_graphs/index.sqlite3-wal', 'local_graphs/secret.json', 'local_graphs/debug.log.1',
        'local_graphs/config.json', 'task_states/.DS_Store', 'task_states/cache/task.json',
        'task_states/tmp.json.bak', 'task_states/token.json', 'task_states/error.log',
        'task_states/console_log.txt', 'novel_chapters/ch_a/agent_log.jsonl',
        'novel_projects/novel_a/files/id_rsa', 'novel_projects/novel_a/auth.json',
        'novel_projects/novel_a/api_key.txt', 'novel_projects/novel_a/files/editor.swo',
        'novel_projects/novel_a/memory/debug.jsonl', 'local_graphs/provider.env.local',
        'novel_projects/novel_a/app_config.json', 'novel_projects/novel_a/files/secret_key.txt',
        'task_states/backend.cfg', 'local_graphs/user.conf', 'local_graphs/private_keys.json',
    ]
    original = {**WRITING, **dict.fromkeys(ignored, b'private')}
    populate(uploads, original)
    archive = tmp_path / 'out.zip'
    backup.create_backup(uploads, archive)
    with ZipFile(archive) as z:
        assert set(z.namelist()) == {'manifest.json', *WRITING}
        assert set(json.loads(z.read('manifest.json'))['files']) == WRITING.keys()
    assert contents(uploads) == original


@pytest.mark.parametrize('fault', ['extra', 'missing', 'checksum', 'size', 'version', 'format',
                                   'manifest missing', 'duplicate key', 'bad types', 'truncated'])
def test_invalid_backup_never_publishes(backup, uploads, tmp_path, fault):
    populate(uploads, WRITING)
    archive, destination = tmp_path / 'bad.zip', tmp_path / 'restored'
    manifest = backup.create_backup(uploads, tmp_path / 'good.zip')
    files = WRITING.copy()
    if fault == 'extra':
        files['local_graphs/new.json'] = b'{}'
    elif fault == 'missing':
        del files[RAW]
    elif fault == 'checksum':
        files[RAW] = bytes(len(WRITING[RAW]))
    elif fault == 'size':
        manifest['files'][RAW]['size'] += 1
    elif fault == 'version':
        manifest['version'] = 999
    elif fault == 'format':
        manifest['format'] = 'other'
    elif fault == 'bad types':
        manifest['version'] = True
        manifest['files']['novel_chapters/ch_a/drafts/scene.md']['size'] = False
    body = json.dumps(manifest)
    if fault == 'duplicate key':
        body = '{"files":{},' + body[1:]
    with ZipFile(archive, 'x') as z:
        if fault != 'manifest missing':
            z.writestr('manifest.json', body)
        for name, data in files.items():
            z.writestr(name, data)
    if fault == 'truncated':
        archive.write_bytes(archive.read_bytes()[:-20])
    original = contents(tmp_path)
    with pytest.raises(ValueError):
        backup.verify_backup(archive)
    with pytest.raises(ValueError):
        backup.restore_backup(archive, destination)
    assert not destination.exists()
    assert contents(tmp_path) == original
    assert set(tmp_path.iterdir()) == {uploads, archive, tmp_path / 'good.zip'}


def write_archive(archive, files, *, mode=None, duplicate=None):
    manifest = {'format': 'fateloom-library', 'version': 1,
                'files': {name: entry(data) for name, data in files.items()}}
    payload = {'manifest.json': json.dumps(manifest).encode(), **files}
    with ZipFile(archive, 'x') as z:
        for name, data in payload.items():
            info = ZipInfo(name)
            if mode and name != 'manifest.json':
                info.external_attr = mode
            z.writestr(info, data)
        if duplicate:
            with pytest.warns(UserWarning):
                z.writestr(duplicate, payload[duplicate])


@pytest.mark.parametrize('name', [
    '../escape', '/absolute', 'C:/x', 'novel_projects/../x', 'novel_projects/./x',
    r'novel_projects/one\two', 'novel_projects//empty', 'novel_projects/a:x',
    'local_graphs/NUL.json', 'local_graphs/COM¹.txt', 'local_graphs/a. ', 'local_graphs/x.',
    'local_graphs/abc\n.json', 'task_states/', 'novel_chapters', 'logs/app.json',
    'local_graphs/.env', 'novel_chapters/ch_a/logs/file.txt', 'task_states/tmp.db',
])
def test_unsafe_member_even_with_correct_hash(backup, tmp_path, name):
    archive, destination = tmp_path / 'bad.zip', tmp_path / 'new'
    write_archive(archive, {name: b'{}'})
    with pytest.raises(ValueError):
        backup.verify_backup(archive)
    with pytest.raises(ValueError):
        backup.restore_backup(archive, destination)
    assert list(tmp_path.iterdir()) == [archive]


@pytest.mark.parametrize('mode', [stat.S_IFLNK << 16, stat.S_IFIFO << 16, stat.S_IFDIR << 16,
                                  stat.FILE_ATTRIBUTE_REPARSE_POINT, stat.FILE_ATTRIBUTE_DIRECTORY])
def test_non_regular_archive_member(backup, tmp_path, mode):
    archive = tmp_path / 'bad.zip'
    write_archive(archive, {RAW: b'outside'}, mode=mode)
    with pytest.raises(ValueError):
        backup.verify_backup(archive)


@pytest.mark.parametrize('alias', [RAW, 'manifest.json', RAW.upper().replace('NOVEL_PROJECTS', 'novel_projects'),
                                   RAW + '/child', RAW.rsplit('/', 1)[0], RAW.replace('files/', 'Files/b')])
def test_duplicate_and_conflicting_paths(backup, tmp_path, alias):
    archive = tmp_path / 'bad.zip'
    if alias in {RAW, 'manifest.json'}:
        write_archive(archive, {RAW: b'text'}, duplicate=alias)
    else:
        write_archive(archive, {RAW: b'text', alias: b'other'})
    with pytest.raises(ValueError):
        backup.verify_backup(archive)


@pytest.mark.parametrize('bad_path, data', [
    ('novel_projects/files/novel_project.json', b'{'),
    (PROJECT, b'{'), (PROJECT, b'null'), (PROJECT, b'{"project_id":"other"}'),
    (PROJECT, b'{"project_id":"novel_a","score":NaN}'), (PROJECT, b'\xff'),
    (CHAPTER, b'[]'), (CHAPTER, b'{}'), (CHAPTER, b'{"chapter_id":"ch_a"}'),
    (CHAPTER, b'{"chapter_id":"wrong","project_id":"novel_a"}'),
    (CHAPTER, b'{"chapter_id":"ch_a","project_id":"../unsafe"}'),
    (CHAPTER, b'{"chapter_id":"ch_a","project_id":"novel_a","draft_text":[]}'),
    ('novel_chapters/ch_a/recovery-draft.json', b'{'),
    ('novel_projects/novel_a/memory/longform/timeline_db.json', b'{}'),
])
def test_invalid_json_rejected_before_publication(backup, uploads, tmp_path, bad_path, data):
    files = {**WRITING, bad_path: data}
    populate(uploads, files)
    archive, restored = tmp_path / 'bad.zip', tmp_path / 'restored'
    with pytest.raises(ValueError, match=bad_path):
        backup.create_backup(uploads, archive)
    assert list(tmp_path.iterdir()) == [uploads]
    assert contents(uploads) == files
    write_archive(archive, files)
    with pytest.raises(ValueError, match=bad_path):
        backup.verify_backup(archive)
    with pytest.raises(ValueError, match=bad_path):
        backup.restore_backup(archive, restored)
    assert not restored.exists()


@pytest.mark.parametrize('where', ['source', 'root', 'subdir', 'file', 'dangling', 'out_parent',
                                   'restore_parent', 'archive'])
def test_reject_links(backup, uploads, tmp_path, where):
    archive = tmp_path / 'safe.zip'
    outside = tmp_path / 'real'
    outside.mkdir()
    original = {PROJECT: WRITING[PROJECT]}
    populate(outside, original)
    backup.create_backup(outside, archive)
    path = {'source': tmp_path / 'link', 'root': uploads / 'novel_projects',
            'subdir': uploads / 'novel_projects/novel_a', 'file': uploads / PROJECT,
            'dangling': uploads / RAW}.get(where, tmp_path / 'link')
    target = {'root': outside / 'novel_projects', 'subdir': (outside / PROJECT).parent,
              'file': outside / PROJECT, 'dangling': tmp_path / 'missing',
              'archive': archive}.get(where, outside)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip('symlinks unavailable')
    output = tmp_path / 'new.zip'
    with pytest.raises(ValueError):
        if where == 'restore_parent':
            backup.restore_backup(archive, path / 'new')
        elif where == 'archive':
            backup.verify_backup(path)
        else:
            backup.create_backup(path if where == 'source' else uploads,
                                 path / 'new.zip' if where == 'out_parent' else output)
    assert not output.exists()
    assert contents(outside) == original


def test_rejects_junction_attributes(backup, uploads, tmp_path, monkeypatch):
    from types import SimpleNamespace

    populate(uploads, WRITING)
    real = Path.lstat

    def junction(path):
        if path == uploads / 'novel_projects':
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return real(path)

    monkeypatch.setattr(Path, 'lstat', junction)
    with pytest.raises(ValueError):
        backup.create_backup(uploads, tmp_path / 'new.zip')


@pytest.mark.parametrize('kind', ['nested_archive', 'existing_archive', 'existing_empty', 'existing_files'])
def test_never_overwrites(backup, uploads, tmp_path, kind):
    populate(uploads, WRITING)
    archive = tmp_path / 'out.zip'
    backup.create_backup(uploads, archive)
    destination = tmp_path / 'new'
    destination.mkdir()
    if kind == 'existing_files':
        populate(destination, {'keep': b'mine'})
    original = contents(tmp_path)
    with pytest.raises((ValueError, FileExistsError)):
        if kind == 'nested_archive':
            backup.create_backup(uploads, uploads / 'new.zip')
        elif kind == 'existing_archive':
            backup.create_backup(uploads, archive)
        else:
            backup.restore_backup(archive, destination)
    assert contents(tmp_path) == original


@pytest.mark.parametrize('mutation', ['replace', 'add', 'remove', 'rewrite'])
def test_source_changed_during_backup(backup, uploads, tmp_path, monkeypatch, mutation):
    populate(uploads, WRITING)
    archive = tmp_path / 'out.zip'
    real = ZipFile.open
    changed = uploads / RAW

    def change_while_archiving(z, name, mode='r', *args, **kwargs):
        if mode == 'w' and getattr(name, 'filename', name) == 'manifest.json':
            if mutation == 'add':
                populate(uploads, {'task_states/late.json': b'{}'})
            elif mutation == 'remove':
                changed.unlink()
            else:
                old = changed.stat()
                if mutation == 'replace':
                    changed.rename(tmp_path / 'previous')
                changed.write_bytes(bytes(old.st_size))
                os.utime(changed, ns=(old.st_atime_ns, old.st_mtime_ns))
        return real(z, name, mode, *args, **kwargs)

    monkeypatch.setattr(ZipFile, 'open', change_while_archiving)
    with pytest.raises(ValueError, match='变'):
        backup.create_backup(uploads, archive)
    assert not archive.exists()
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == [uploads]


def test_archive_changed_during_restore(backup, uploads, tmp_path, monkeypatch):
    populate(uploads, WRITING)
    archive, destination = tmp_path / 'backup.zip', tmp_path / 'new'
    backup.create_backup(uploads, archive)
    real = ZipFile.open

    def append_while_reading(z, name, *args, **kwargs):
        if name == RAW:
            with archive.open('ab') as file:
                file.write(b'changed')
        return real(z, name, *args, **kwargs)

    monkeypatch.setattr(ZipFile, 'open', append_while_reading)
    with pytest.raises(ValueError, match='变'):
        backup.restore_backup(archive, destination)
    assert set(tmp_path.iterdir()) == {archive, uploads}


def test_destination_appears_during_restore(backup, uploads, tmp_path, monkeypatch):
    populate(uploads, WRITING)
    archive, destination = tmp_path / 'backup.zip', tmp_path / 'new'
    backup.create_backup(uploads, archive)
    real = ZipFile.open

    def competing_process(z, name, *args, **kwargs):
        if name == RAW:
            destination.mkdir()
        return real(z, name, *args, **kwargs)

    monkeypatch.setattr(ZipFile, 'open', competing_process)
    with pytest.raises(FileExistsError):
        backup.restore_backup(archive, destination)
    assert list(destination.iterdir()) == []
    assert set(tmp_path.iterdir()) == {archive, uploads, destination}


def cli(*args):
    return subprocess.run([sys.executable, '-X', 'utf8', '-S', SCRIPT, *args],
                          capture_output=True, encoding='utf-8', timeout=20)


def test_cli_offline_round_trip(uploads, tmp_path):
    populate(uploads, WRITING)
    archive, restored = tmp_path / 'example.zip', tmp_path / 'new'
    help_text = cli('--help').stdout
    assert '离线' in help_text and '旧版' in help_text
    for args in [('create', uploads, archive), ('verify', archive), ('restore', archive, restored)]:
        result = cli(*args)
        assert result.returncode == 0, result.stderr
        assert str(len(WRITING)) in result.stdout
    assert contents(restored) == WRITING
    archive.write_bytes(b'bad')
    error = cli('verify', archive)
    assert error.returncode and 'ZIP' in error.stderr and 'Traceback' not in error.stderr


def test_cli_refuses_sql_source(uploads, tmp_path):
    populate(uploads, {**WRITING, 'fateloom.sqlite3': b'database'})
    archive = tmp_path / 'example.zip'
    error = cli('create', uploads, archive)
    assert error.returncode and 'python library.py backup <new.zip>' in error.stderr
    assert not archive.exists()


def test_preserve_writing_names_and_raw_bytes(backup, uploads, tmp_path):
    files = {
        'novel_projects/novel_a/style/controller/references/files/style_ref_123_secret_garden.epub': b'book',
        'novel_projects/novel_a/files/raw.json': b'not app JSON',
        'novel_projects/novel_a/memory/world_settings.json': b'{}',
        'novel_chapters/ch_a/drafts/a_secret.md': b'\x00' * (1024 * 1024 + 1),
    }
    populate(uploads, files)
    archive, dest = tmp_path / 'out.zip', tmp_path / 'dest'
    backup.create_backup(uploads, archive)
    backup.restore_backup(archive, dest)
    assert contents(dest) == files


@pytest.mark.skipif(os.name != 'posix', reason='POSIX permission bits')
def test_private_output(backup, uploads, tmp_path):
    populate(uploads, WRITING)
    archive, destination = tmp_path / 'out.zip', tmp_path / 'restored'
    backup.create_backup(uploads, archive)
    backup.restore_backup(archive, destination)
    assert not archive.stat().st_mode & 0o077
    assert not destination.stat().st_mode & 0o077


def test_legacy_backup_cannot_silently_export_a_postgres_mount(uploads, tmp_path):
    (uploads / '.fateloom-library').write_text('postgres:example')
    archive = tmp_path / 'empty.zip'
    result = cli('create', uploads, archive)
    assert result.returncode and 'library.py backup' in result.stderr
    assert not archive.exists()


def test_windows_rename_uses_birthtime_for_cross_api_checks(backup, monkeypatch):
    from types import SimpleNamespace
    common = dict(st_dev=1, st_ino=12, st_size=78, st_mtime_ns=2, st_birthtime_ns=1)
    path = SimpleNamespace(**common, st_ctime_ns=1)
    handle = SimpleNamespace(**common, st_ctime_ns=8)
    monkeypatch.setattr(backup, 'sys', SimpleNamespace(platform='win32'))
    assert backup._stamp(path) == backup._stamp(handle)
    handle.st_birthtime_ns = 9
    assert backup._stamp(path) != backup._stamp(handle)
