"""小说引擎 API 路由分片。"""

from ... import writing_store as library
from .utils import *  # noqa: F403, F401
from . import utils as _novel_utils
from .schemas import (
    CheckpointCompareRequest,
    CheckpointRollbackRequest,
    model_to_payload,
    parse_json_payload,
)

@novel_bp.route('/project/<project_id>/checkpoints', methods=['GET'])
def list_project_checkpoints(project_id: str):
    """项目级 checkpoint 总览。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        current_checkpoint_id = request.args.get('current_checkpoint_id', '')
        checkpoints = _novel_utils._list_project_checkpoint_summaries(project_id, current_checkpoint_id)
        chapters = chapter_repo.list_by_project(project_id)
        rollback_count = sum(1 for item in checkpoints if item.get('is_rollback'))

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "project_name": project.get('name', ''),
                "narrative_state_summary": _novel_utils._state_size_summary(project.get('narrative_state', {})),
                "chapters_count": len(chapters),
                "checkpoints_count": len(checkpoints),
                "rollback_count": rollback_count,
                "checkpoints": checkpoints,
            }
        })

    except Exception as e:
        logger.error(f"列出项目 checkpoint 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/<checkpoint_id>', methods=['GET'])
def get_project_checkpoint(project_id: str, checkpoint_id: str):
    """读取项目 checkpoint manifest 和可选状态内容。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        include_state = request.args.get('include_state', 'false').lower() == 'true'
        normalized_id, manifest, manifest_path = _novel_utils._load_checkpoint_manifest(project_id, checkpoint_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "checkpoint 不属于该项目"}), 404

        data = {
            "project_id": project_id,
            "checkpoint_id": normalized_id,
            "checkpoint": _novel_utils._checkpoint_summary(manifest, manifest_path),
            "manifest": manifest,
        }
        if include_state:
            states = {}
            for version in ('before', 'update', 'after'):
                state_path = _novel_utils._resolve_checkpoint_path(manifest.get(version, ''), _novel_utils._checkpoint_root(project_id))
                if state_path and library.exists(state_path):
                    states[version] = _novel_utils._load_json_file(state_path)
            data['states'] = states

        return jsonify({"success": True, "data": data})

    except Exception as e:
        logger.error(f"读取项目 checkpoint 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/<checkpoint_id>/diff', methods=['GET'])
def get_project_checkpoint_diff(project_id: str, checkpoint_id: str):
    """读取项目历史 checkpoint diff。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        normalized_id, manifest, manifest_path = _novel_utils._load_checkpoint_manifest(project_id, checkpoint_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "checkpoint 不属于该项目"}), 404

        diff_path = _novel_utils._resolve_checkpoint_path(manifest.get('diff', ''), _novel_utils._checkpoint_root(project_id))
        if not diff_path:
            return jsonify({"success": False, "error": "非法 diff 路径"}), 400
        if not library.exists(diff_path):
            return jsonify({"success": False, "error": "diff 文件不存在"}), 404

        with library.reader(diff_path) as f:
            diff_content = f.read()

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "checkpoint_id": normalized_id,
                "diff": diff_content,
                "diff_stats": _novel_utils._diff_stats(diff_content),
                "manifest": manifest,
                "checkpoint": _novel_utils._checkpoint_summary(manifest, manifest_path),
            }
        })

    except Exception as e:
        logger.error(f"读取项目 checkpoint diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/compare', methods=['GET', 'POST'])
def compare_project_checkpoint_state(project_id: str):
    """当前状态 vs 任意历史状态，或两个历史状态之间的可视化 diff 数据。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        if request.method == 'POST':
            raw_data = request.get_json(silent=True) or {}
        else:
            raw_data = request.args.to_dict()
        checkpoint_alias = raw_data.get('checkpoint_id') or ''
        if 'right_checkpoint' not in raw_data and checkpoint_alias:
            raw_data = {**raw_data, 'right_checkpoint': checkpoint_alias}
        schema, error = parse_json_payload(CheckpointCompareRequest, raw_data)
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        left_checkpoint = data.get('left_checkpoint') or ''
        left_version = data.get('left_version') or 'current'
        right_checkpoint = data.get('right_checkpoint') or checkpoint_alias or ''
        right_version = data.get('right_version') or 'after'

        # 常用场景：不传 left 时，用当前状态对比右侧历史状态。
        left_checkpoint_id, left_manifest, left_state, left_path = _novel_utils._read_checkpoint_state(project_id, left_checkpoint, left_version)
        if left_state is None:
            return jsonify({"success": False, "error": "左侧状态不存在或参数非法"}), 404

        if not right_checkpoint and right_version != 'current':
            return jsonify({"success": False, "error": "缺少右侧 checkpoint id"}), 400
        right_checkpoint_id, right_manifest, right_state, right_path = _novel_utils._read_checkpoint_state(project_id, right_checkpoint, right_version)
        if right_state is None:
            return jsonify({"success": False, "error": "右侧状态不存在或参数非法"}), 404

        left_label = _novel_utils._state_label_for_diff(left_checkpoint_id or 'current', left_version)
        right_label = _novel_utils._state_label_for_diff(right_checkpoint_id or 'current', right_version)
        diff_content = _novel_utils._json_diff(left_state, right_state, left_label, right_label)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "left": {
                    "checkpoint_id": left_checkpoint_id,
                    "version": left_version,
                    "path": left_path,
                    "summary": _novel_utils._state_size_summary(left_state),
                    "manifest": left_manifest,
                },
                "right": {
                    "checkpoint_id": right_checkpoint_id,
                    "version": right_version,
                    "path": right_path,
                    "summary": _novel_utils._state_size_summary(right_state),
                    "manifest": right_manifest,
                },
                "diff": diff_content,
                "diff_stats": _novel_utils._diff_stats(diff_content),
            }
        })

    except Exception as e:
        logger.error(f"对比 checkpoint 状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/<checkpoint_id>/rollback', methods=['POST'])
@library.atomic_route
def rollback_project_checkpoint(project_id: str, checkpoint_id: str):
    """回滚项目叙事状态到任意历史 checkpoint 的 before/after 状态。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        raw_data = request.get_json(silent=True) or {}
        if 'target_version' not in raw_data and raw_data.get('version'):
            raw_data = {**raw_data, 'target_version': raw_data.get('version')}
        schema, error = parse_json_payload(CheckpointRollbackRequest, raw_data)
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        target_version = data.get('target_version') or 'before'
        normalized_version = _novel_utils._state_version_id(target_version)
        if normalized_version not in {'before', 'after'}:
            return jsonify({"success": False, "error": "target_version 只能是 before 或 after"}), 400

        normalized_id, manifest, target_state, target_path = _novel_utils._read_checkpoint_state(project_id, checkpoint_id, normalized_version)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "checkpoint 不属于该项目"}), 404
        if target_state is None:
            return jsonify({"success": False, "error": f"checkpoint 缺少 {normalized_version} 状态"}), 404

        current_state = project.get('narrative_state', {}) or {}
        rollback_update = {
            "operation": "rollback",
            "source_checkpoint_id": normalized_id,
            "source_checkpoint": manifest,
            "target_version": normalized_version,
            "reason": data.get('reason', ''),
            "created_at": datetime.now().isoformat(),
        }
        source_chapter_id = str(manifest.get('chapter_id') or 'project')
        rollback_checkpoint = checkpoint_repo.save_narrative_state_checkpoint(
            project_id=project_id,
            chapter_id=f"{source_chapter_id}_rollback",
            before_state=current_state,
            update_state=rollback_update,
            after_state=target_state,
            merge_strategy="rollback",
        )

        project = project_repo.update_narrative_state(project_id, target_state)
        if library.current:
            timeline_repo.replace_state(project_id, _novel_utils._normalize_timeline_events(target_state.get('timeline')))

        # 若源章节存在，补充章节元数据，Review 页仍能展示本次回滚。
        source_chapter = chapter_repo.get(source_chapter_id.removesuffix('_rollback'))
        if source_chapter:
            source_chapter['narrative_state_writeback_status'] = 'rolled_back'
            source_chapter['narrative_state_confirmed'] = False
            source_chapter['confirmed_narrative_state'] = target_state
            source_chapter['narrative_state_rollback_source_checkpoint'] = {
                **manifest,
                "manifest": f"{normalized_id}.json",
            }
            source_chapter['narrative_state_rollback_checkpoint'] = rollback_checkpoint
            source_chapter['narrative_state_checkpoint'] = rollback_checkpoint
            chapter_repo.save(source_chapter)
            try:
                chapter_repo.save_structured_markdown(source_chapter['chapter_id'], source_chapter)
            except Exception:
                if library.current:
                    raise
                logger.warning(f"保存章节 Markdown 失败，已跳过: {source_chapter.get('chapter_id')}")

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "checkpoint_id": normalized_id,
                "target_version": normalized_version,
                "narrative_state": project.get('narrative_state', {}),
                "checkpoint": rollback_checkpoint,
                "status": "rolled_back",
            }
        })

    except Exception as e:
        logger.error(f"项目 checkpoint 回滚失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500
