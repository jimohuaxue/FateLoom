"""Manual continuity review and opt-in, read-only model suggestions."""
from flask import jsonify, request
from pydantic import ValidationError

from .. import novel_bp
from ... import writing_store as store
from ...services import continuity, memory_suggestions
from ...utils.locale import t
from .recovery import chapter_path, draft_path


def _saved_source(project_id, source):
    continuity._require_project(project_id)
    chapter = continuity._source(project_id, source.chapter_id)
    if not chapter:
        raise continuity.ContinuityError('missing', 404)
    if chapter.get('updated_at') != source.source_revision:
        raise continuity.ContinuityError('sourceChanged', 409)
    if chapter.get('generation_task_id') or chapter.get('status') in ('planning', 'generating', 'reviewing'):
        raise continuity.ContinuityError('busy', 409)
    if continuity._rolled_back(chapter):
        raise continuity.ContinuityError('rolledBack', 409)
    if store.exists(draft_path(source.chapter_id)):
        raise continuity.ContinuityError('draft', 409)
    text = chapter.get('draft_text')
    if not isinstance(text, str) or not text.strip():
        raise continuity.ContinuityError('emptyText')
    if len(text) > 12000:
        raise continuity.ContinuityError('tooLong', 413)
    return text, chapter['chapter_number']


@novel_bp.route('/project/<project_id>/continuity/suggest', methods=['POST'])
def suggest_continuity(project_id):
    try:
        source = memory_suggestions.Source.model_validate(request.get_json(silent=True))
        records = continuity._path(project_id)
        path = chapter_path(source.chapter_id)
        with store.locked(path):
            text, number = _saved_source(project_id, source)
        items = memory_suggestions.extract(project_id, source, text)
        with store.locked(path):
            if (text, number) != _saved_source(project_id, source):
                raise continuity.ContinuityError('sourceChanged', 409)
            existing = continuity._read(records)['entries']
        suggestions = memory_suggestions.validated(items, source, text, existing)
        return jsonify(success=True, data={'suggestions': suggestions})
    except ValidationError:
        return jsonify(success=False, error=t('continuity.errors.invalid')), 400
    except continuity.ContinuityError as exc:
        return jsonify(success=False, error=t('continuity.errors.' + str(exc))), exc.status


@novel_bp.route('/project/<project_id>/continuity', methods=['GET', 'POST'])
@novel_bp.route('/project/<project_id>/continuity/<entry_id>', methods=['PUT', 'DELETE'])
@novel_bp.route('/project/<project_id>/continuity/<entry_id>/review', methods=['POST'])
def project_continuity(project_id, entry_id=None):
    try:
        if request.method in ('GET', 'HEAD'):
            data = continuity.overview(project_id)
        else:
            if request.method == 'DELETE':
                model = continuity.Change
            elif entry_id and request.method == 'POST':
                model = continuity.Review
            else:
                model = continuity.Fact
            change = model.model_validate(request.get_json(silent=True))
            data = continuity.change_entry(project_id, change, entry_id)
        return jsonify(success=True, data=data)
    except ValidationError:
        return jsonify(success=False, error=t('continuity.errors.invalid')), 400
    except continuity.ContinuityError as exc:
        return jsonify(success=False, error=t('continuity.errors.' + str(exc))), exc.status
