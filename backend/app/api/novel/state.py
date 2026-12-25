"""小说引擎 API 路由分片。"""

from ... import writing_store as library
from .utils import *  # noqa: F403, F401
from . import utils as _novel_utils
from .schemas import (
    AuthorPreferencesUpdateRequest,
    NarrativeStateUpdateRequest,
    model_to_payload,
    parse_json_payload,
)

@novel_bp.route('/project/<project_id>/narrative-state', methods=['GET'])
def get_narrative_state(project_id: str):
    """获取叙事状态（角色状态、关系、伏笔、时间线）"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        return jsonify({
            "success": True,
            "data": project.get('narrative_state', {})
        })

    except Exception as e:
        logger.error(f"获取叙事状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/narrative-state', methods=['PUT'])
@library.atomic_route
def update_narrative_state(project_id: str):
    """更新叙事状态（章节生成后写回）"""
    try:
        schema, error = parse_json_payload(NarrativeStateUpdateRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        project = project_repo.update_narrative_state(project_id, data)
        if library.current:
            timeline_repo.replace_state(project_id, _novel_utils._normalize_timeline_events(data.get('timeline')))

        return jsonify({
            "success": True,
            "data": project
        })

    except Exception as e:
        logger.error(f"更新叙事状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/author-preferences', methods=['GET'])
def get_author_preferences(project_id: str):
    """获取作者长期偏好。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404
        return jsonify({
            "success": True,
            "data": project.get('author_preferences') or {}
        })
    except Exception as e:
        logger.error(f"获取作者偏好失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/author-preferences', methods=['PUT'])
@library.atomic_route
def update_author_preferences(project_id: str):
    """手动更新作者长期偏好。"""
    try:
        schema, error = parse_json_payload(AuthorPreferencesUpdateRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        project = project_repo.update_author_preferences(project_id, data)
        return jsonify({
            "success": True,
            "data": project.get('author_preferences') or {}
        })
    except Exception as e:
        logger.error(f"更新作者偏好失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/timeline', methods=['GET'])
def get_project_timeline_database(project_id: str):
    """长篇级时间线工作台数据。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        events = timeline_repo.get_project_events(project_id)
        if not events and not (library.current and library.exists(timeline_repo._timeline_db_path(project_id))):
            events = _novel_utils._normalize_timeline_events((project.get('narrative_state') or {}).get('timeline', []))
        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "events": events,
                "count": len(events),
            }
        })
    except Exception as e:
        logger.error(f"获取长篇时间线失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/next-chapter-recommendation', methods=['GET'])
def get_next_chapter_recommendation(project_id: str):
    """自动下一章推荐卡。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404
        return jsonify({
            "success": True,
            "data": _novel_utils._build_next_chapter_recommendation(project)
        })
    except Exception as e:
        logger.error(f"生成下一章推荐失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/chapters/consistency-check', methods=['GET', 'POST'])
def check_project_chapter_consistency(project_id: str):
    """多章连续生成后的批量一致性校验。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        data = request.get_json(silent=True) or {}
        chapter_ids = data.get('chapter_ids') or request.args.get('chapter_ids', '')
        if isinstance(chapter_ids, str):
            chapter_ids = [item.strip() for item in chapter_ids.split(',') if item.strip()]

        if chapter_ids:
            chapters = [chapter_repo.get(chapter_id) for chapter_id in chapter_ids]
            chapters = [chapter for chapter in chapters if chapter and chapter.get('project_id') == project_id]
        else:
            chapters = chapter_repo.list_by_project(project_id)

        result = _novel_utils._chapter_batch_issues(chapters)
        result['project_id'] = project_id
        result['project_name'] = project.get('name', '')
        return jsonify({"success": True, "data": result})

    except Exception as e:
        logger.error(f"章节批量一致性校验失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500
