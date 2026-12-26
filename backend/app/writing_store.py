"""Transactional writing documents shared by the desktop and server.

Keys are portable paths relative to uploads, never absolute machine paths.
A process uses one library. No fallback to a different writer on DB errors.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
from functools import wraps
import io
import json
import logging
import os
import shutil
from pathlib import Path, PurePosixPath
import sqlite3
import threading
import uuid

from .utils import atomic_io


current: Store | None = None
SCHEMA_VERSION = 1


def classify(key):
    parts = PurePosixPath(key).parts
    if not parts or key != '/'.join(parts) or any(
            part in ('', '.', '..') or '\\' in part or ':' in part or '\x00' in part for part in parts):
        raise ValueError('Invalid library key')
    if len(parts) == 2 and key.endswith('.json'):
        return {'local_graphs': 'graph', 'task_states': 'task'}.get(parts[0])
    if len(parts) < 3:
        return None
    tail = '/'.join(parts[2:])
    if parts[0] == 'novel_projects':
        if tail.startswith('memory/') and tail.endswith(('.json', '.patch')):
            return 'timeline' if tail == 'memory/longform/timeline_db.json' else 'state'
        return {'novel_project.json': 'project', 'extracted_text.txt': 'materials'}.get(tail)
    if parts[0] == 'novel_chapters':
        if tail.startswith('versions/') and tail.endswith('.json'):
            return 'version'
        if tail.startswith('drafts/') and tail.endswith('.md'):
            return 'section'
        return {'chapter.json': 'chapter', 'full_chapter.md': 'markdown',
                'recovery-draft.json': 'draft', 'usage.json': 'usage'}.get(tail)
    return None


class Store:
    def __init__(self, root, engine, dsn=''):
        self.root = Path(root).resolve()
        self.engine = engine
        self.dsn = dsn
        self.file = self.root / 'fateloom.sqlite3'
        self.local = threading.local()
        self.lock = threading.RLock()
        self.root.mkdir(parents=True, exist_ok=True)
        if engine not in ('sqlite', 'postgres') or (engine == 'postgres' and not dsn):
            raise ValueError('Choose sqlite or configure FATELOOM_DATABASE_URL for postgres')
        if engine == 'sqlite':
            if self.file.is_symlink():
                raise ValueError('Linked library database')
            conn = self.connect()
            try:
                if conn.execute('PRAGMA journal_mode=WAL').fetchone()[0] != 'wal':
                    raise RuntimeError('SQLite WAL unavailable')
            finally:
                conn.close()
        self.fts = False
        self.identity = None
        self.mount = None
        with self.transaction():
            self.query('CREATE TABLE IF NOT EXISTS fl_schema (id INTEGER PRIMARY KEY, version INTEGER NOT NULL)')
            self.query('INSERT INTO fl_schema VALUES (1, ?) ON CONFLICT (id) DO NOTHING', (SCHEMA_VERSION,))
            if self.query('SELECT version FROM fl_schema WHERE id=1') != [(SCHEMA_VERSION,)]:
                raise RuntimeError('Unsupported FateLoom library version')
            self.query('CREATE TABLE IF NOT EXISTS fl_identity (id INTEGER PRIMARY KEY, uuid TEXT NOT NULL)')
            self.query('INSERT INTO fl_identity VALUES (1, ?) ON CONFLICT (id) DO NOTHING', (uuid.uuid4().hex,))
            self.identity = self.query('SELECT uuid FROM fl_identity WHERE id=1')[0][0]
            identity = 'INTEGER PRIMARY KEY' if self.engine == 'sqlite' else 'BIGSERIAL PRIMARY KEY'
            self.query(f'''CREATE TABLE IF NOT EXISTS fl_documents (
                row_id {identity}, doc_key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, project_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL, payload TEXT NOT NULL, revision BIGINT NOT NULL,
                modified TEXT NOT NULL, search_text TEXT NOT NULL)''')
            self.query('CREATE INDEX IF NOT EXISTS fl_project_docs ON fl_documents(kind, project_id)')
            self.query('CREATE INDEX IF NOT EXISTS fl_chapter_docs ON fl_documents(chapter_id, kind)')

            if self.engine == 'sqlite':
                try:
                    self.local.conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fl_search USING fts5(body, tokenize='trigram')")
                except sqlite3.OperationalError as exc:
                    if 'no such module' not in str(exc) and 'no such tokenizer' not in str(exc):
                        raise
                else:
                    self.fts = True
                    # Also rebuild if an older SQLite without FTS edited this library.
                    self.query('CREATE TABLE IF NOT EXISTS fl_search_meta (id INTEGER PRIMARY KEY, dirty INTEGER NOT NULL)')
                    if not self.query('SELECT id FROM fl_search_meta WHERE id=1 AND dirty=0'):
                        self.query('DELETE FROM fl_search')
                        self.query("INSERT INTO fl_search(rowid,body) SELECT rowid,search_text FROM fl_documents WHERE search_text<>''")
                        self.query('INSERT OR REPLACE INTO fl_search_meta VALUES (1,0)')

    def connect(self):
        if self.engine == 'postgres':
            import psycopg2
            return psycopg2.connect(self.dsn, connect_timeout=5)
        mode = 'rw' if getattr(self, 'identity', None) else 'rwc'
        conn = sqlite3.connect(f'{self.file.as_uri()}?mode={mode}', uri=True, timeout=10, isolation_level=None)
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA synchronous=FULL')
        return conn

    @contextmanager
    def transaction(self, write=True):
        if getattr(self.local, 'conn', None) is not None:
            try:
                yield self
            except BaseException:
                self.local.failed = True
                raise
            return
        with self.lock if write else nullcontext():
            with self._outer_transaction(write):
                yield self

    @contextmanager
    def _outer_transaction(self, write):
        if self.mount:
            try:
                marker = self.mount.read_text(encoding='ascii').strip()
            except OSError as exc:
                raise RuntimeError('Missing library mount') from exc
            if marker != self.engine + ':' + self.identity:
                raise RuntimeError('Changed library mount')
        db = self.connect()
        self.local.conn = db
        self.local.failed = False
        self.local.undo = ExitStack()
        self.local.removals = set()
        committing = False
        try:
            if self.engine == 'sqlite':
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            elif write:
                # Serialize short read/modify/write operations across backend processes.
                self.query('SELECT pg_advisory_xact_lock(70710001)')
            else:
                self.query('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            if self.identity:
                expected = [(self.identity, SCHEMA_VERSION)]
                if self.query('SELECT i.uuid,s.version FROM fl_identity i JOIN fl_schema s ON s.id=i.id WHERE i.id=1') != expected:
                    raise RuntimeError('Library identity or schema changed while running')
            yield self
            if self.local.failed:
                raise RuntimeError('Aborted library transaction')
            committing = True
            db.commit()
        except BaseException:
            db.rollback()
            # A disconnected PostgreSQL commit may already have succeeded.
            # Preserve its files rather than risk removing a committed asset.
            if not committing or self.engine == 'sqlite':
                self.local.undo.close()
            raise
        else:
            for directory in self.local.removals:
                try:
                    if directory.resolve() == directory and directory.is_dir():
                        shutil.rmtree(directory)
                except OSError:
                    logging.getLogger(__name__).warning('Could not remove committed asset directory %s', directory)
        finally:
            self.local.removals = None
            self.local.undo = None
            self.local.conn = None
            db.close()

    def on_rollback(self, callback, *args, **kwargs):
        undo = getattr(self.local, 'undo', None)
        if undo is not None:
            undo.callback(callback, *args, **kwargs)

    def query(self, statement, params=()):
        conn = self.local.conn
        cursor = conn.cursor()
        try:
            cursor.execute(statement.replace('?', '%s') if self.engine == 'postgres' else statement, params)
            return cursor.fetchall() if cursor.description else []
        except BaseException:
            self.local.failed = True
            raise
        finally:
            cursor.close()

    def get(self, key):
        with self.transaction(write=False):
            rows = self.query('SELECT payload FROM fl_documents WHERE doc_key=?', (key,))
            return rows[0][0] if rows else None

    def put(self, key, content):
        kind = classify(key)
        if not kind:
            raise ValueError('Unsupported library document')
        parts = key.split('/')
        pid = parts[1] if parts[0] == 'novel_projects' else ''
        cid = parts[1] if parts[0] == 'novel_chapters' else ''
        obj = json.loads(content) if key.endswith('.json') else None
        if kind in ('project', 'chapter'):
            if not isinstance(obj, dict) or obj.get(kind + '_id') != parts[1]:
                raise ValueError('Document ID mismatch')
            pid = obj['project_id']
        modified = str(obj.get('updated_at') or obj.get('created_at') or '') if isinstance(obj, dict) else ''
        fields = []
        if kind == 'project':
            fields = [obj.get(k) for k in ('name', 'genre', 'core_hook', 'hook', 'theme')]
            fields.extend(c.get('name') for c in obj.get('characters') or [] if isinstance(c, dict))
        elif kind == 'chapter':
            fields = [obj.get('title'), obj.get('draft_text', obj.get('draft'))]
        elif kind == 'timeline':
            fields = [e.get('event') or e.get('description') or e.get('summary') for e in obj if isinstance(e, dict)]
        search = '\n'.join(v for v in fields if isinstance(v, str)).casefold()
        with self.transaction():
            if cid and not pid:
                owner = self.query("SELECT project_id FROM fl_documents WHERE kind='chapter' AND chapter_id=?", (cid,))
                if not owner:
                    raise ValueError('Chapter metadata required before dependent records')
                pid = owner[0][0]
            if kind == 'chapter':
                owner = self.query("SELECT project_id FROM fl_documents WHERE doc_key=?", (key,))
                if owner and owner[0][0] != pid:
                    raise ValueError('Cannot reassign chapters')
                if not self.query("SELECT 1 FROM fl_documents WHERE kind='project' AND project_id=?", (pid,)):
                    raise ValueError('Chapter has no parent book')
            self.query("""INSERT INTO fl_documents
                (doc_key,kind,project_id,chapter_id,payload,revision,modified,search_text)
                VALUES (?,?,?,?,?,1,?,?) ON CONFLICT(doc_key) DO UPDATE SET
                payload=excluded.payload, revision=fl_documents.revision+1,
                modified=excluded.modified, search_text=excluded.search_text""",
                (key, kind, pid, cid, content, modified, search))

            if self.fts and kind in ('project','chapter','timeline'):
                row, = self.query('SELECT row_id FROM fl_documents WHERE doc_key=?', (key,))[0]
                self.query('DELETE FROM fl_search WHERE rowid=?', (row,))
                if search:
                    self.query('INSERT INTO fl_search(rowid, body) VALUES (?,?)', (row, search))
            self._mark_unindexed()

    def _mark_unindexed(self):
        if not self.fts and self.engine == 'sqlite':
            if self.query("SELECT 1 FROM sqlite_master WHERE name='fl_search_meta'"):
                self.query('UPDATE fl_search_meta SET dirty=1')

    def key(self, path):
        return Path(path).resolve().relative_to(self.root).as_posix()

    def delete(self, column, value):
        if column not in ('chapter_id', 'project_id', 'doc_key') or not value:
            raise ValueError('Invalid deletion scope')
        with self.transaction():
            if column in ('project_id', 'chapter_id'):
                # Resolve only folders from stored book/chapter keys. Never feed
                # request parameters or absolute paths to filesystem cleanup.
                keys = self.query(f"SELECT doc_key,kind FROM fl_documents WHERE {column}=? AND kind IN ('project','chapter')", (value,))
                for key, kind in keys:
                    if classify(key) != kind:
                        raise ValueError('Unexpected asset owner')
                    directory = (self.root / key).parent
                    for name in (('files', 'style') if kind == 'project' else ('logs',)):
                        self.local.removals.add(directory / name)
            if self.fts:
                self.query(f'DELETE FROM fl_search WHERE rowid IN (SELECT row_id FROM fl_documents WHERE {column}=?)', (value,))
            self.query(f'DELETE FROM fl_documents WHERE {column}=?', (value,))
            self._mark_unindexed()

    def chapters(self, pid):
        with self.transaction(write=False):
            rows = self.query("SELECT payload FROM fl_documents WHERE kind='chapter' AND project_id=?", (pid,))
        return sorted((json.loads(row[0]) for row in rows), key=lambda c: c.get('chapter_number', 0))

    def books(self, query, offset, limit, library):
        term = query.strip().casefold()
        args = []
        clause = ''
        if library and term:
            if self.fts and len(term) >= 3 and '\x00' not in term:
                match = 'row_id IN (SELECT rowid FROM fl_search WHERE body MATCH ?)'
                args.append('"' + term.replace('"','""') + '"')
            else:
                match = 'instr(search_text, ?) > 0' if self.engine == 'sqlite' else 'strpos(search_text, ?) > 0'
                args.append(term)
            clause = ' AND project_id IN (SELECT project_id FROM fl_documents WHERE ' + match + ')'
        if library:
            # Select the visible book IDs and counts before fetching large
            # payloads. Both queries share one consistent read snapshot.
            selected = "SELECT project_id,modified FROM fl_documents WHERE kind='project'" + clause
            with self.transaction(write=False):
                total = self.query('SELECT count(*) FROM (' + selected + ') matched', args)[0][0]
                rows = self.query(f"""WITH matched AS ({selected}), stats AS (
                        SELECT project_id, count(*) AS n, max(modified) AS latest
                        FROM fl_documents WHERE kind='chapter' GROUP BY project_id
                    ), page AS (
                        SELECT m.project_id, coalesce(s.n,0) AS n,
                               CASE WHEN s.latest>m.modified THEN s.latest ELSE m.modified END AS stamp
                        FROM matched m LEFT JOIN stats s ON m.project_id=s.project_id
                        ORDER BY stamp DESC, m.project_id DESC LIMIT ? OFFSET ?
                    ) SELECT d.payload,p.n,p.stamp FROM page p JOIN fl_documents d
                      ON d.project_id=p.project_id AND d.kind='project'
                      ORDER BY p.stamp DESC,p.project_id DESC""", [*args, limit, offset])
            page = [dict(json.loads(raw), chapters_count=count, updated_at=stamp) for raw, count, stamp in rows]
        else:
            # The original metadata endpoint intentionally excludes character
            # names, prose and events from the search scope.
            with self.transaction(write=False):
                rows = self.query("SELECT payload FROM fl_documents WHERE kind='project' ORDER BY modified DESC,project_id DESC")
            items = [json.loads(raw) for raw, in rows]
            if term:
                items = [doc for doc in items if any(term in str(doc.get(k) or '').casefold()
                         for k in ('name', 'genre', 'core_hook', 'hook', 'theme'))]
            total = len(items)
            page = items[offset:offset+limit]
        return dict(data=page, count=len(page), total=total, unreadable=0, has_more=offset+len(page)<total)


def has_legacy_files(root):
    patterns = ('novel_projects/*/novel_project.json', 'novel_chapters/*/chapter.json',
                'local_graphs/*.json', 'task_states/*.json')
    return any(next(root.glob(pattern), None) is not None for pattern in patterns)


def configure(root, engine='auto', dsn=''):
    """Never switch an existing library implicitly, even after a failed mount."""
    global current
    root = Path(root).resolve()
    marker = root / '.fateloom-library'
    identity = marker.read_text(encoding='ascii').strip() if marker.exists() else None
    sqlite_file = (root / 'fateloom.sqlite3').exists()
    if engine == 'auto':
        if identity and not identity.startswith('sqlite:'):
            raise RuntimeError('Server library needs explicit postgres configuration')
        engine = 'files' if not identity and not sqlite_file and has_legacy_files(root) else 'sqlite'
    if engine == 'files':
        if identity or sqlite_file:
            raise RuntimeError('This directory already belongs to SQL storage')
        current = None
        return None
    if identity and not identity.startswith(engine + ':'):
        raise RuntimeError('Storage backend mismatch')
    if engine == 'sqlite' and identity and not sqlite_file:
        raise RuntimeError('Library file missing. Restore a backup before starting.')
    if sqlite_file and engine != 'sqlite':
        raise RuntimeError('Use a separate data directory for PostgreSQL')
    if has_legacy_files(root):
        raise RuntimeError('Existing books found. Back up and migrate into a new directory first.')
    db = Store(root, engine, dsn)
    expected = engine + ':' + db.identity
    if identity and identity != expected:
        raise RuntimeError('Library identity mismatch. Check the database and uploads mount.')
    if not identity and engine == 'postgres':
        with db.transaction(write=False):
            if db.query('SELECT 1 FROM fl_documents LIMIT 1'):
                raise RuntimeError('Database already contains books. Restore its matching uploads mount.')
    if not identity:
        atomic_io.atomic_write_text(str(marker), expected + '\n')
    db.mount = marker
    current = db
    return db


def transaction():
    return current.transaction() if current else nullcontext()


def read_text(path):
    if not current:
        return Path(path).read_text(encoding='utf-8')
    value = current.get(current.key(path))
    if value is None:
        raise FileNotFoundError(str(path))
    return value


def reader(path):
    return io.StringIO(read_text(path)) if current else open(path, encoding='utf-8')


def exists(path):
    if not current:
        return os.path.exists(path)
    with current.transaction(write=False):
        return bool(current.query('SELECT 1 FROM fl_documents WHERE doc_key=?', (current.key(path),)))


def paths(folder):
    if not current:
        root = Path(folder)
        return [p for p in root.iterdir() if p.is_file() and not p.is_symlink()] if root.is_dir() else []
    prefix = current.key(folder) + '/'
    with current.transaction(write=False):
        rows = current.query('SELECT doc_key FROM fl_documents WHERE substr(doc_key,1,?)=?', (len(prefix), prefix))
    return [current.root / k for (k,) in rows if '/' not in k[len(prefix):]]


def remove(path):
    if current:
        current.delete('doc_key', current.key(path))
    else:
        Path(path).unlink(missing_ok=True)


def atomic_write_text(path, content):
    if current:
        current.put(current.key(path), content)
    else:
        atomic_io.atomic_write_text(path, content)


def atomic_write_json(path, value):
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def locked(path):
    # For SQL, take the database lock before reading a revision. Keep this
    # context short: never hold a write transaction during a model request.
    return current.transaction() if current else atomic_io.path_lock(path)


class _Reject(Exception):
    def __init__(self, response):
        self.response = response


def atomic_route(handler):
    """Roll back also when a Flask handler catches an exception and returns 4xx/5xx."""
    @wraps(handler)
    def run(*args, **kwargs):
        if not current:
            return handler(*args, **kwargs)
        from flask import make_response
        try:
            with current.transaction():
                response = make_response(handler(*args, **kwargs))
                if response.status_code >= 400:
                    raise _Reject(response)
                return response
        except _Reject as rejected:
            return rejected.response
    return run
