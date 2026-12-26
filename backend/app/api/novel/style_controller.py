"""Project-level Style Controller API."""

from .utils import *  # noqa: F403,F401
from . import _compat_threading

from ...services import style_controller as style_service
from ...services.style_controller import StyleControllerError


def _start_style_analysis_task(project_id: str, reference_ids: list[str] | None = None) -> str:
    """Start background style-reference analysis and return task_id."""
    task_manager = TaskManager()
    refs = reference_ids or []
    task_id = task_manager.create_task(
        task_type="style_reference_analysis",
        metadata={"project_id": project_id, "reference_ids": refs},
    )
    current_locale = get_locale()

    def run_analyze():
        set_locale(current_locale)
        task_manager.mark_task_active(task_id)
        try:
            task_manager.update_task(
                task_id,
                status=TaskStatus.PROCESSING,
                progress=0,
                message="正在准备文风参考分析...",
            )
            target_ids = list(refs)
            if not target_ids:
                current_refs = style_service.list_style_references(project_id)
                target_ids = [
                    item.get("reference_id")
                    for item in current_refs
                    if item.get("reference_id") and item.get("analysis_status") != "analyzed"
                ]
            target_ids = [str(item) for item in target_ids if item]
            total = len(target_ids)
            if total <= 0:
                task_manager.complete_task(task_id, {
                    "project_id": project_id,
                    "references": style_service.list_style_references(project_id),
                    "analyzed": [],
                    "errors": [],
                })
                return

            analyzed = []
            errors = []
            for index, reference_id in enumerate(target_ids, 1):
                progress = max(1, min(95, int((index - 1) / total * 90)))
                task_manager.update_task(
                    task_id,
                    progress=progress,
                    message=f"正在分析文风参考 {index}/{total}...",
                    progress_detail={
                        "current_stage": "style_reference_analysis",
                        "current_stage_name": "文风画像抽取",
                        "current_item": reference_id,
                        "current_index": index,
                        "total": total,
                    },
                )
                try:
                    analyzed.append(style_service.analyze_style_reference(project_id, reference_id))
                except Exception as exc:
                    errors.append({"reference_id": reference_id, "error": str(exc)})
                task_manager.update_task(
                    task_id,
                    progress=max(5, min(98, int(index / total * 95))),
                    message=f"已完成 {index}/{total} 个文风参考分析",
                )

            result = {
                "project_id": project_id,
                "references": style_service.list_style_references(project_id),
                "analyzed": analyzed,
                "errors": errors,
            }
            if errors and not analyzed:
                task_manager.update_task(
                    task_id,
                    status=TaskStatus.FAILED,
                    progress=100,
                    message="文风参考分析失败",
                    error="全部文风参考分析失败",
                    result=result,
                )
            else:
                task_manager.complete_task(task_id, result)
        except Exception as exc:
            logger.error("文风参考分析任务失败: %s", exc)
            task_manager.fail_task(task_id, str(exc))
        finally:
            task_manager.mark_task_inactive(task_id)

    thread = _compat_threading().Thread(target=run_analyze, daemon=True)
    thread.start()
    return task_id


@novel_bp.route('/style/parser-capabilities', methods=['GET'])
def get_style_parser_capabilities():
    """返回文风参考文件解析能力，供前端提示 MOBI/AZW3/EQU 解析质量。"""
    try:
        return jsonify({"success": True, "data": style_service.style_parser_capabilities()})
    except Exception as exc:
        logger.error("读取文风解析能力失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style-references', methods=['GET'])
def list_project_style_references(project_id: str):
    """列出项目文风参考书。"""
    try:
        refs = style_service.list_style_references(project_id)
        return jsonify({"success": True, "data": {"project_id": project_id, "references": refs}})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        logger.error("列出文风参考失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style-references/upload', methods=['POST'])
def upload_project_style_references(project_id: str):
    """上传文风参考书，支持 TXT/MD/EPUB/PDF；MOBI/AZW3/EQU 为 best-effort。"""
    try:
        files = request.files.getlist('files')
        refs = style_service.upload_style_references(project_id, files)
        return jsonify({"success": True, "data": {"project_id": project_id, "references": refs}})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("上传文风参考失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style-references/<reference_id>/analyze', methods=['POST'])
def analyze_project_style_reference(project_id: str, reference_id: str):
    """分析单本文风参考书，生成抽象风格画像。默认后台任务执行。"""
    try:
        payload = request.get_json(silent=True) or {}
        sync = bool(payload.get('sync') or request.args.get('sync') == 'true')
        if sync:
            ref = style_service.analyze_style_reference(project_id, reference_id)
            return jsonify({"success": True, "data": {"project_id": project_id, "reference": ref}})
        task_id = _start_style_analysis_task(project_id, [reference_id])
        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "status": "analyzing",
                "message": "文风参考分析任务已启动",
            },
        })
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("分析文风参考失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style-references/analyze', methods=['POST'])
def analyze_project_style_references_batch(project_id: str):
    """批量分析文风参考书。默认后台任务执行；payload 可传 reference_ids。"""
    try:
        payload = request.get_json(silent=True) or {}
        reference_ids = payload.get('reference_ids') if isinstance(payload.get('reference_ids'), list) else []
        sync = bool(payload.get('sync') or request.args.get('sync') == 'true')
        if sync:
            refs = style_service.list_style_references(project_id)
            if not reference_ids:
                reference_ids = [item.get('reference_id') for item in refs if item.get('analysis_status') != 'analyzed']
            results = []
            errors = []
            for reference_id in reference_ids:
                try:
                    results.append(style_service.analyze_style_reference(project_id, str(reference_id)))
                except Exception as exc:  # keep batch going
                    errors.append({"reference_id": reference_id, "error": str(exc)})
            return jsonify({
                "success": not errors,
                "data": {"project_id": project_id, "references": results, "errors": errors},
                "error": "部分文风参考分析失败" if errors else None,
            }), 207 if errors and results else (400 if errors else 200)

        task_id = _start_style_analysis_task(project_id, [str(item) for item in reference_ids] if reference_ids else None)
        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "status": "analyzing",
                "message": "文风参考批量分析任务已启动",
            },
        })
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("批量分析文风参考失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style-references/<reference_id>', methods=['DELETE'])
def delete_project_style_reference(project_id: str, reference_id: str):
    """删除一本项目文风参考书及其解析文本。"""
    try:
        deleted = style_service.delete_style_reference(project_id, reference_id)
        return jsonify({"success": True, "data": {"project_id": project_id, "reference_id": reference_id, "deleted": deleted}})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        logger.error("删除文风参考失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style/mix', methods=['POST'])
def mix_project_style(project_id: str):
    """按多本文风参考权重和滑杆参数生成项目级文风配置，但不自动应用。"""
    try:
        payload = request.get_json(silent=True) or {}
        result = style_service.mix_style_profiles(project_id, payload)
        return jsonify({"success": True, "data": result})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("混合项目文风失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style/preview', methods=['POST'])
def preview_project_style(project_id: str):
    """用当前/候选文风配置改写一小段文本，预览风格效果。"""
    try:
        payload = request.get_json(silent=True) or {}
        result = style_service.preview_style(project_id, payload)
        return jsonify({"success": True, "data": result})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("预览项目文风失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style/apply', methods=['POST'])
def apply_project_style(project_id: str):
    """将候选/最近混合文风配置应用到 project.style。"""
    try:
        payload = request.get_json(silent=True) or {}
        project = style_service.apply_style_config(project_id, payload)
        return jsonify({"success": True, "data": project})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("应用项目文风失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style/history', methods=['GET'])
def list_project_style_history(project_id: str):
    """列出文风应用/回滚历史。"""
    try:
        history = style_service.list_style_history(project_id)
        return jsonify({"success": True, "data": {"project_id": project_id, "history": history}})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        logger.error("列出文风历史失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style/history/<version_id>', methods=['GET'])
def get_project_style_history(project_id: str, version_id: str):
    """读取单个文风历史版本。"""
    try:
        history = style_service.get_style_history(project_id, version_id)
        return jsonify({"success": True, "data": history})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        logger.error("读取文风历史失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500


@novel_bp.route('/project/<project_id>/style/history/<version_id>/rollback', methods=['POST'])
def rollback_project_style_history(project_id: str, version_id: str):
    """回滚到某个文风历史版本的 before/after 状态。"""
    try:
        payload = request.get_json(silent=True) or {}
        project = style_service.rollback_style_version(project_id, version_id, payload)
        return jsonify({"success": True, "data": project})
    except StyleControllerError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("回滚文风历史失败: %s", exc)
        return jsonify({"success": False, "error": str(exc), "traceback": traceback.format_exc()}), 500
