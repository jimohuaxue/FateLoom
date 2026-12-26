"""Author-confirmed facts grounded in saved chapter revisions."""
from contextlib import nullcontext
import json
from pathlib import Path
import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .. import writing_store as store
from ..models import ChapterManager, NovelProjectManager


CONTEXT_LIMIT = 3000
_ID = r'^[a-zA-Z0-9_-]{1,128}$'


class ContinuityError(Exception):
    def __init__(self, key, status=400):
        super().__init__(key)
        self.status = status


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    version: int = Field(ge=0)


class Review(Change):
    decision: Literal['accept', 'ignore']


class Fact(Change):
    chapter_id: str = Field(pattern=_ID)
    source_revision: str = Field(min_length=1, max_length=80)
    quote: str = Field(min_length=1, max_length=500)
    character: str = Field(min_length=1, max_length=80)
    kind: Literal['knowledge', 'identity', 'alias', 'location', 'relationship', 'secret', 'event', 'foreshadowing']
    topic: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=300)
    reveal_chapter: int | None = Field(default=None, ge=1)
    stage: Literal['planted', 'developed', 'resolved', 'abandoned'] | None = None


def _path(project_id):
    if not isinstance(project_id, str) or not re.fullmatch(_ID, project_id):
        raise ContinuityError('missing', 404)
    return Path(NovelProjectManager._get_state_dir(project_id)) / 'continuity.json'


def _read(path):
    try:
        return json.loads(store.read_text(path))
    except FileNotFoundError:
        return {'version': 0, 'entries': []}


def _source(project_id, chapter_id):
    if not re.fullmatch(_ID, chapter_id):
        return None
    chapter = ChapterManager.get_chapter(chapter_id)
    if chapter and chapter.get('project_id') == project_id and chapter.get('chapter_id') == chapter_id:
        return chapter


def _rolled_back(chapter):
    return (chapter.get('narrative_state_writeback_status') == 'rolled_back'
            and not chapter.get('narrative_state_confirmed'))


def _verified_fact(project_id, change):
    chapter = _source(project_id, change.chapter_id)
    if not chapter:
        raise ContinuityError('missing', 404)
    if _rolled_back(chapter):
        raise ContinuityError('rolledBack', 409)
    if change.source_revision != chapter.get('updated_at'):
        raise ContinuityError('sourceChanged', 409)
    if change.quote not in (chapter.get('draft_text') or ''):
        raise ContinuityError('badQuote')
    number = chapter['chapter_number']
    if change.reveal_chapter is not None and change.reveal_chapter < number:
        raise ContinuityError('badReveal')
    if (change.kind == 'foreshadowing') != bool(change.stage):
        raise ContinuityError('invalid')
    return {**change.model_dump(exclude={'version'}), 'chapter_number': number,
            'reveal_chapter': change.reveal_chapter or number, 'status': 'confirmed'}


def _require_project(project_id):
    project = NovelProjectManager.get_project(project_id)
    if not project or project.get('project_id') != project_id:
        raise ContinuityError('missing', 404)


def _topic(entry):
    return entry['character'], entry['kind'], entry['topic']


def _order(entry):
    return entry['reveal_chapter'], entry['revision']


def _flag_conflict(candidate, previous):
    """Compare with the most recent state at reveal time, including same-chapter corrections."""
    if candidate['kind'] == 'foreshadowing':
        if not previous:
            if candidate['stage'] != 'planted':
                candidate.update(status='pending', conflict='noPlant')
            return
        if previous['stage'] in ('planted', 'developed') and candidate['stage'] != 'planted':
            return
        conflict = 'stage'
    elif not previous or previous['value'] == candidate['value']:
        return
    else:
        conflict = 'different'
    candidate.update(status='pending', conflict=conflict, conflict_id=previous['id'],
                     conflict_revision=previous['revision'])


def _inspect(project_id, entries):
    """Derive validity without writing on read. Load each source chapter just once."""
    by_source = {}
    result = [dict(entry) for entry in entries]
    for entry in result:
        if entry['status'] in ('confirmed', 'pending'):
            by_source.setdefault(entry['chapter_id'], []).append(entry)
    for chapter_id, records in by_source.items():
        chapter = _source(project_id, chapter_id)
        for entry in records:
            if not chapter:
                reason = 'missing'
            elif _rolled_back(chapter):
                reason = 'rolledBack'
            elif (entry['source_revision'] != chapter.get('updated_at')
                  or entry['chapter_number'] != chapter.get('chapter_number')
                  or entry['quote'] not in (chapter.get('draft_text') or '')):
                reason = 'sourceChanged'
            else:
                continue
            entry.update(status='stale', reason=reason)
    # A later review or backfill may have changed the reference fact even when
    # both saved quotes are intact. Compare pending changes after all confirmed
    # entries at the same reveal chapter, without changing the persisted order.
    if any(e['status'] == 'pending' for e in result):
        latest = {}
        for entry in sorted(result, key=lambda e: (e['reveal_chapter'], e['status'] == 'pending', e['revision'])):
            if entry['status'] == 'confirmed':
                latest[_topic(entry)] = (entry['id'], entry['revision'])
            elif entry['status'] == 'pending':
                expected = (entry.get('conflict_id'), entry.get('conflict_revision'))
                if latest.get(_topic(entry), (None, None)) != expected:
                    entry.update(status='stale', reason='conflictChanged')
    return result


def overview(project_id):
    path = _path(project_id)
    with store.current.transaction(write=False) if store.current else nullcontext():
        _require_project(project_id)
        data = _read(path)
        return {**data, 'entries': _inspect(project_id, data['entries'])}


def change_entry(project_id, change, entry_id=None):
    path = _path(project_id)
    with store.locked(path):
        _require_project(project_id)
        data = _read(path)
        if data['version'] != change.version:
            raise ContinuityError('outdated', 409)
        entries = data['entries']
        old = next((entry for entry in entries if entry['id'] == entry_id), None)
        if entry_id and not old:
            raise ContinuityError('missing', 404)
        if old and old['status'] == 'revoked':
            raise ContinuityError('outdated', 409)
        if isinstance(change, Review):
            current = next(e for e in _inspect(project_id, entries) if e['id'] == entry_id)
            if current['status'] != 'pending':
                raise ContinuityError('outdated', 409)
            old['status'] = 'confirmed' if change.decision == 'accept' else 'ignored'
            old['revision'] = data['version'] + 1
        elif isinstance(change, Fact):
            entry = {'id': entry_id or uuid4().hex, 'revision': data['version'] + 1,
                     **_verified_fact(project_id, change)}
            related = [e for e in entries if e['status'] == 'confirmed' and e['id'] != entry['id']
                       and _topic(e) == _topic(entry) and e['reveal_chapter'] <= entry['reveal_chapter']]
            valid = (e for e in _inspect(project_id, related) if e['status'] == 'confirmed')
            _flag_conflict(entry, max(valid, key=_order, default=None))
            if old:
                entries.remove(old)
            entries.append(entry)
        else:
            old['status'] = 'revoked'
        data['version'] += 1
        result = _inspect(project_id, entries)
        store.atomic_write_json(path, data)
        return {**data, 'entries': result}


def context_for_chapter(project_id, chapter_number, character=None):
    """Include only knowledge available when this chapter starts. Evidence can contain spoilers."""
    if type(chapter_number) is not int or chapter_number <= 1:
        return ''
    try:
        path = _path(project_id)
        with store.current.transaction(write=False) if store.current else nullcontext():
            entries = [entry for entry in _read(path)['entries']
                       if entry['status'] == 'confirmed' and entry['reveal_chapter'] < chapter_number
                       and (character is None or entry['character'] == character)]
            if not entries:
                return ''
            _require_project(project_id)
            entries = _inspect(project_id, entries)
    except ContinuityError:
        return ''
    lines = []
    remaining = CONTEXT_LIMIT
    seen = set()
    for entry in sorted(entries, key=_order, reverse=True):
        if entry['status'] != 'confirmed' or _topic(entry) in seen:
            continue
        seen.add(_topic(entry))
        stage = f" ({entry['stage']})" if entry.get('stage') else ''
        line = (f"{entry['character']} | {entry['kind']} {entry['topic']}{stage} | {entry['value']} "
                f"[揭示于第{entry['reveal_chapter']}章，来源第{entry['chapter_number']}章 {entry['chapter_id']}]")
        line = ' '.join(line.split())
        if len(line) <= remaining:
            lines.append(line)
            remaining -= len(line) + 1
    return '\n'.join(lines)
