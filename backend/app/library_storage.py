"""Offline, transactional import/export of a portable FateLoom writing library."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

from .library_backup import _files
from .writing_store import classify


def _walk(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Expected a real library directory')
    for path in root.iterdir():
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ValueError('Linked library entries are not portable')
        if path.is_dir():
            yield from _walk(path)
        elif path.is_file():
            yield path
        else:
            raise ValueError('Unexpected file type')


def _copy_asset(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    before = src.stat()
    with src.open('rb') as reader, dest.open('xb') as writer:
        shutil.copyfileobj(reader, writer)
    after = src.stat()
    if (before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_ino, after.st_mtime_ns, dest.stat().st_size):
        raise RuntimeError('Source changed during backup. Stop the app and try again.')


def _check_attachments(project, files):
    # Older project records have only original name and size. Match those
    # against remaining files, without relying on an absolute source path.
    available = {p.name: p.stat().st_size for p in files.iterdir()
                 if p.is_file() and not p.is_symlink()} if files.is_dir() else {}
    entries = project.get('files') or []
    for item in sorted(entries, key=lambda x: not x.get('saved_filename')):
        name = item.get('saved_filename')
        size = item.get('size')
        if not name:
            name = next((n for n, s in available.items() if s == size), None)
        if name not in available or available.pop(name) != size:
            raise ValueError('Missing or truncated attachment for ' + project['project_id'])


def export_tree(db, destination):
    """Materialize a read-consistent SQL snapshot, plus the local attachments."""
    destination = Path(destination).resolve()
    if destination.is_relative_to(db.root):
        raise ValueError('Export outside the working library')
    destination.mkdir(parents=True, exist_ok=False)
    with db.transaction(write=False):
        books = set()
        rows = db.query('SELECT doc_key, kind, project_id FROM fl_documents ORDER BY doc_key')
        for key, kind, pid in rows:
            if kind != classify(key) or not kind:
                raise ValueError('Unexpected database record')
            path = destination / key
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('x', encoding='utf-8', newline='') as stream:
                stream.write(db.get(key))
            if kind == 'project':
                books.add(key.split('/')[1])
        # Preserve supplemental documents from earlier versions too, using the
        # same exclusions and link checks as the portable archive writer.
        chapters = {key.split('/')[1] for key, kind, _ in rows if kind == 'chapter'}
        for asset, _ in _files(db.root, root=True):
            relative = asset.relative_to(db.root)
            folder, owner = relative.parts[:2]
            if folder == 'novel_projects' and owner not in books:
                continue
            if folder == 'novel_chapters' and owner not in chapters:
                continue
            if classify(relative.as_posix()):
                raise ValueError('Ambiguous file and SQL records: ' + relative.as_posix())
            _copy_asset(asset, destination / relative)
        for pid in books:
            book = destination / 'novel_projects' / pid
            _check_attachments(json.loads((book / 'novel_project.json').read_text(encoding='utf-8')), book / 'files')
    return len(rows)


def import_tree(db, source):
    """Import only into an empty database. Never write into the source tree."""
    source = Path(source)
    if db.root == source.resolve() or db.root.is_relative_to(source.resolve()):
        raise ValueError('Choose a new location separate from the source')
    entries = []
    assets = []
    for file in _walk(source):
        key = file.relative_to(source).as_posix()
        kind = classify(key)
        if kind:
            entries.append(({'project': 0, 'chapter': 1}.get(kind, 2), key, kind))
        else:
            assets.append(key)
    with db.transaction():
        if db.query('SELECT 1 FROM fl_documents LIMIT 1'):
            raise ValueError('Import requires an empty database')
        for _, key, kind in sorted(entries):
            raw = (source / key).read_bytes().decode('utf-8')
            if kind in ('project','chapter','graph','task'):
                data = json.loads(raw)
                expected = key.split('/')[1] if kind in ('project','chapter') else Path(key).stem
                if not isinstance(data, dict) or data.get(kind + '_id') != expected:
                    raise ValueError('Record ID mismatch in ' + key)
            if kind == 'project':
                _check_attachments(data, (source / key).parent / 'files')
            db.put(key, raw)
            if db.get(key) != raw:
                raise RuntimeError('Import verification failed for ' + key)
        if db.query('SELECT count(*) FROM fl_documents')[0][0] != len(entries):
            raise RuntimeError('Record count mismatch')
        for key in assets:
            _copy_asset(source / key, db.root / key)
    return len(entries)
