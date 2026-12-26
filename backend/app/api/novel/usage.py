"""Read-only metering and per-project, non-secret pricing settings."""
import re

from flask import jsonify, request

from .. import novel_bp
from ... import chapter_usage as usage, writing_store as store
from ...config import Config
from ...models import ChapterManager, NovelProjectManager


@novel_bp.route('/project/<project_id>/pricing', methods=['GET', 'PUT'])
def pricing(project_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', project_id):
        return jsonify(success=False, error='Invalid project'), 404
    path = usage.pricing_path(project_id)
    with store.locked(path):
        project = NovelProjectManager.get_project(project_id)
        if not project or project.get('project_id') != project_id:
            return jsonify(success=False, error='Missing project'), 404
        if request.method == 'PUT':
            try:
                policy = usage.validate_policy(request.get_json(silent=True))
            except ValueError as exc:
                return jsonify(success=False, error=str(exc)), 400
            store.atomic_write_json(path, policy)
        else:
            policy = usage.policy_for(project_id)
    return jsonify(success=True, data={**policy, 'uses_default': not policy['default_model'],
                                      'default_model': policy['default_model'] or Config.LLM_MODEL_NAME})


@novel_bp.get('/chapter/<chapter_id>/usage')
def chapter_usage(chapter_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', chapter_id):
        return jsonify(success=False, error='Invalid chapter'), 404
    chapter = ChapterManager.get_chapter(chapter_id)
    if not chapter or chapter.get('chapter_id') != chapter_id:
        return jsonify(success=False, error='Missing chapter'), 404
    return jsonify(success=True, data=usage.summary(chapter['project_id'], chapter_id))
