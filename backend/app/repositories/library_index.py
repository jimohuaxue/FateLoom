"""Disposable local search index. Only saved works and public search fields enter it."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from stat import S_ISREG

from ..utils.atomic_io import path_lock


def _sources(projects, chapters, chapter_ids):
    for book in projects.iterdir():
        if not book.is_dir() or book.is_symlink() or not (book / 'novel_project.json').is_file():
            continue
        yield 'book', book.name, book / 'novel_project.json'
        yield 'timeline', book.name, book / 'memory/longform/timeline_db.json'
        for chapter_id in chapter_ids.get(book.name, ()):
            folder = chapters / chapter_id
            if not folder.is_symlink():
                yield 'chapter', chapter_id, folder / 'chapter.json'


def _document(kind, key, path, chapter_ids):
    """Ignore recovery copies, version history, agent prompts and private card fields."""
    if path.is_symlink():
        return None
    try:
        with path.open(encoding='utf-8') as stream:
            value = json.load(stream)
    except (OSError, ValueError):
        return None
    if kind == 'timeline' and isinstance(value, list):
        fields = [item.get('event') or item.get('description') or item.get('summary')
                  for item in value if isinstance(item, dict)
                  and (not item.get('chapter_id') or str(item['chapter_id']) in chapter_ids.get(key, ()))]
        pid = key
    elif kind == 'book' and isinstance(value, dict) and value.get('project_id') == key:
        pid = key
        fields = [value.get(k) for k in ('name', 'genre', 'core_hook', 'hook', 'theme')]
        cards = value.get('characters')
        if isinstance(cards, list):
            fields.extend(c.get('name') for c in cards if isinstance(c, dict))
    elif kind == 'chapter' and isinstance(value, dict) and value.get('chapter_id') == key:
        pid = value.get('project_id')
        fields = [value.get('title'), value.get('draft_text', value.get('draft'))]
    else:
        return None
    if isinstance(pid, str) and pid:
        return pid, '\n'.join(f for f in fields if isinstance(f, str)).casefold()
    return None


def _refresh(db, projects, chapters, chapter_ids):
    # One row per source file. Reconcile deletes and atomic replacements even
    # when they happened outside this process (e.g. a restored backup).
    db.execute('CREATE TABLE IF NOT EXISTS files (source TEXT UNIQUE, stamp TEXT NOT NULL)')
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(pid UNINDEXED, body, tokenize='trigram')")
    previous = {s: (row, stamp) for row, s, stamp in db.execute('SELECT rowid, source, stamp FROM files')}
    for kind, key, path in _sources(projects, chapters, chapter_ids):
        try:
            stat = path.lstat()
            if not S_ISREG(stat.st_mode):
                continue
        except OSError:
            continue
        source = f'{kind}/{key}'
        signature = f'{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}:{stat.st_ino}'
        if kind == 'timeline':
            signature += ':' + json.dumps(sorted(chapter_ids.get(key, ())))
        old = previous.pop(source, None)
        if old:
            if old[1] == signature:
                continue
            db.execute('DELETE FROM docs WHERE rowid=?', (old[0],))
            db.execute('DELETE FROM files WHERE rowid=?', (old[0],))
        document = _document(kind, key, path, chapter_ids)
        if document:
            row = db.execute('INSERT INTO files VALUES (?,?)', (source, signature)).lastrowid
            db.execute('INSERT INTO docs(rowid,pid,body) VALUES (?,?,?)', (row, *document))
    for row, _ in previous.values():
        db.execute('DELETE FROM docs WHERE rowid=?', (row,))
        db.execute('DELETE FROM files WHERE rowid=?', (row,))


def matching_books(term: str, chapter_ids: dict[str, set[str]], projects_dir: str, chapters_dir: str) -> set[str]:
    """Literal, Unicode case-folded substring search. JSON always wins over the cache."""
    projects = Path(projects_dir)
    chapters = Path(chapters_dir)
    cache = projects / '.library-v1.sqlite3'
    try:
        if cache.is_symlink():
            raise sqlite3.OperationalError('Refusing a linked index')
        with path_lock(cache), closing(sqlite3.connect(cache, timeout=1)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            _refresh(db, projects, chapters, chapter_ids)
            if len(term) < 3 or '\x00' in term:
                # FTS5 trigram cannot match one or two characters, e.g. 李白.
                rows = db.execute('SELECT DISTINCT pid FROM docs WHERE instr(body, ?) > 0', (term,))
            else:
                literal = '"' + term.replace('"', '""') + '"'
                rows = db.execute('SELECT DISTINCT pid FROM docs WHERE body MATCH ?', (literal,))
            return {row[0] for row in rows}
    except sqlite3.Error:
        # Read-only storage, busy or corrupt index, SQLite without the trigram tokenizer.
        return {doc[0] for source in _sources(projects, chapters, chapter_ids)
                if (doc := _document(*source, chapter_ids)) and term in doc[1]}