"""小说引擎 API 路由分片。"""

from datetime import datetime
from functools import wraps
from ...writing_store import locked as path_lock
from .recovery import chapter_path, draft_path, reopen_chapter

from ... import writing_store as library
from .utils import *  # noqa: F403, F401
from . import utils as _novel_utils
from .schemas import (
    ChapterRollbackStateRequest,
    ChapterUpdateRequest,
    RecoveryDraftRequest,
    ConfirmNarrativeStateRequest,
    model_to_payload,
    parse_json_payload,
)


_TERMINAL_TASK_STATUSES = {TaskStatus.COMPLETED.value, TaskStatus.FAILED.value}  # noqa: F405
def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _chapter_generation_blocker(chapter: dict) -> dict | None:
    """Return blocking task info only when a generation task is plausibly active.

    Older failure paths and backend restarts may leave ``generation_task_id`` in the
    chapter JSON while the worker is gone. Treat terminal, missing, or not-active
    in this backend process as finished so failed chapters can be deleted instead
    of being locked forever.
    """
    task_id = chapter.get('generation_task_id')
    if not task_id:
        return None

    task_manager = TaskManager()  # noqa: F405
    task = task_manager.get_task(task_id)
    if not task:
        return None

    task_status = getattr(task.status, 'value', task.status)
    if task_status in _TERMINAL_TASK_STATUSES:
        return None

    if not task_manager.is_task_active(task_id):
        logger.warning(  # noqa: F405
            "章节生成任务不在当前进程活跃集合中，按遗留锁处理并允许删除: chapter_id=%s task_id=%s status=%s",
            chapter.get('chapter_id'),
            task_id,
            task_status,
        )
        return None

    updated_at = task.updated_at if isinstance(task.updated_at, datetime) else _parse_iso_datetime(task.updated_at)
    return {
        "task_id": task_id,
        "task_status": task_status,
        "task_updated_at": updated_at.isoformat() if updated_at else None,
    }


@novel_bp.route('/chapter/<chapter_id>', methods=['GET'])
def get_chapter(chapter_id: str):
    """获取章节详情"""
    try:
        chapter = reopen_chapter(chapter_id)

        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        return jsonify({
            "success": True,
            "data": chapter
        })

    except Exception as e:
        logger.error(f"获取章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


def _read_draft(chapter_id):
    path = draft_path(chapter_id)
    return json.loads(library.read_text(path)) if library.exists(path) else None


def _conflict(key='draftConflict'):
    return jsonify(success=False, error=t('novel.recovery.' + key)), 409


def _require_idle_chapter(operation):
    @wraps(operation)
    def checked(chapter_id, **kwargs):
        with path_lock(chapter_path(chapter_id)):
            chapter = reopen_chapter(chapter_id)
            if chapter and chapter.get('generation_task_id'):
                return _conflict('busy')
            if chapter and library.exists(draft_path(chapter_id)):
                return _conflict()
            return operation(chapter_id, **kwargs)
    return checked


@novel_bp.route('/chapter/<chapter_id>/draft', methods=['GET', 'PUT', 'DELETE'])
@library.atomic_route
def recovery_draft(chapter_id):
    """One recovery copy per chapter, separate from canonical text and snapshots."""
    with path_lock(chapter_path(chapter_id)):
        chapter = reopen_chapter(chapter_id)
        if not chapter:
            return jsonify(success=False, error=t('novel.recovery.chapterMissing')), 404
        try:
            current = _read_draft(chapter_id)
        except (OSError, ValueError):
            return jsonify(success=False, error=t('novel.recovery.draftUnreadable')), 500
        if request.method == 'GET':
            return jsonify(success=True, data=current)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(success=False, error=t('novel.recovery.badDraft')), 400
        if payload.get('saved_at') != (current or {}).get('saved_at'):
            return _conflict()
        path = draft_path(chapter_id)
        if request.method == 'DELETE':
            library.remove(path)
            return jsonify(success=True)
        if chapter.get('generation_task_id'):
            return _conflict('busy')
        model, error = parse_json_payload(RecoveryDraftRequest, payload)
        if error:
            return jsonify(error), 400
        if model.base_updated_at != chapter['updated_at']:
            return _conflict()
        data = model_to_payload(model)
        data['saved_at'] = datetime.now().isoformat(timespec='microseconds')
        atomic_write_json(str(path), data)
        return jsonify(success=True, data={'saved_at': data['saved_at']})


@novel_bp.route('/chapter/<chapter_id>', methods=['PUT'])
@library.atomic_route
def update_chapter(chapter_id: str):
    """Save the author's changes, checking the revision under the same lock."""
    schema, error = parse_json_payload(ChapterUpdateRequest, request.get_json(silent=True) or {})
    if error:
        return jsonify(error), 400
    data = model_to_payload(schema)
    with path_lock(chapter_path(chapter_id)):
        chapter = reopen_chapter(chapter_id)
        if not chapter:
            return jsonify(success=False, error=t('novel.recovery.chapterMissing')), 404
        if chapter.get('generation_task_id'):
            return _conflict('busy')
        if 'base_updated_at' in data and data['base_updated_at'] != chapter.get('updated_at'):
            return _conflict()
        # A null stamp means the editor opened before a draft existed.
        # exclude_none drops that distinction, so check fields explicitly.
        uses_drafts = 'draft_saved_at' in schema.model_fields_set
        if uses_drafts and schema.draft_saved_at != (_read_draft(chapter_id) or {}).get('saved_at'):
            return _conflict()
        manuscript = ('draft_text', 'title', 'summary')
        changed = any(k in data and data[k] != chapter.get(k) for k in manuscript)
        if changed:
            chapter_repo.save_version(chapter_id, reason=data.get('version_reason') or 'before manual edit')
        for key in (*manuscript, 'scenes', 'narrative_state_update'):
            if key in data:
                chapter[key] = data[key]
        if 'draft_text' in data:
            chapter['word_count'] = len(chapter['draft_text'])
        chapter_repo.save(chapter)
        if changed:
            chapter_repo.save_structured_markdown(chapter_id, chapter)
        if uses_drafts and schema.draft_saved_at:
            library.remove(draft_path(chapter_id))
        return jsonify(success=True, data=chapter)


@novel_bp.route('/chapter/<chapter_id>', methods=['DELETE'])
@library.atomic_route
def delete_chapter(chapter_id: str):
    """删除章节，并从所属小说项目的章节索引中移除。"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        blocker = _chapter_generation_blocker(chapter)
        if blocker:
            return jsonify({
                "success": False,
                "error": "章节仍在生成中，请等待任务结束后再删除",
                "data": blocker,
            }), 409

        project_id = chapter.get('project_id')
        project = project_repo.get(project_id) if project_id else None
        if not project:
            return jsonify({"success": False, "error": "章节所属项目不存在"}), 404

        success = chapter_repo.delete(chapter_id)
        if not success:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        if library.current:
            timeline_repo.append_chapter_events(project_id, chapter, [])
            state = project.get('narrative_state') or {}
            events = _novel_utils._normalize_timeline_events(state.get('timeline'))
            remaining = [e for e in events if not isinstance(e, dict) or e.get('chapter_id') != chapter_id]
            if len(events) != len(remaining):
                project = project_repo.update_narrative_state(project_id, {**state, 'timeline': remaining})
        project_chapters = project.get('chapters') or []
        if chapter_id in project_chapters:
            project['chapters'] = [cid for cid in project_chapters if cid != chapter_id]
            project_repo.save(project)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "chapter_id": chapter_id,
                "deleted": True,
            },
            "message": f"章节 {chapter_id} 已删除"
        })

    except Exception as e:
        logger.error(f"删除章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/versions', methods=['GET'])
def list_chapter_versions(chapter_id: str):
    """列出章节正文版本快照。"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        versions = chapter_repo.list_versions(chapter_id)
        return jsonify({
            "success": True,
            "data": {
                "versions": versions,
                "count": len(versions),
            }
        })
    except Exception as e:
        logger.error(f"列出章节版本失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/version/<version_id>/diff', methods=['GET'])
def diff_chapter_version(chapter_id: str, version_id: str):
    """查看当前章节正文与历史版本正文 diff。"""
    try:
        diff = chapter_repo.diff_version(chapter_id, version_id)
        if diff is None:
            return jsonify({"success": False, "error": "章节版本不存在"}), 404
        return jsonify({"success": True, "data": {"diff": diff}})
    except Exception as e:
        logger.error(f"章节版本 diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/version/<version_id>/restore', methods=['POST'])
@library.atomic_route
@_require_idle_chapter
def restore_chapter_version(chapter_id: str, version_id: str):
    """将章节正文/标题/摘要回滚到指定版本。"""
    try:
        restored = chapter_repo.restore_version(chapter_id, version_id)
        if not restored:
            return jsonify({"success": False, "error": "章节版本不存在"}), 404
        return jsonify({"success": True, "data": restored})
    except Exception as e:
        logger.error(f"章节版本恢复失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/confirm-state', methods=['POST'])
@library.atomic_route
@_require_idle_chapter
def confirm_narrative_state(chapter_id: str):
    """确认并写回叙事状态更新（§14.3: 状态写回需人工确认）"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        state_update = chapter.get('narrative_state_update')
        if not state_update:
            return jsonify({"success": False, "error": "该章节没有叙事状态更新"}), 400

        raw_data = request.get_json(silent=True) or {}
        schema, error = parse_json_payload(ConfirmNarrativeStateRequest, raw_data)
        if error:
            return jsonify(error), 400
        data = {**model_to_payload(schema), **({"narrative_state": raw_data.get("narrative_state")} if raw_data.get("narrative_state") else {})}
        if data.get('narrative_state'):
            state_update = data.get('narrative_state')
        merge_strategy = data.get('merge_strategy', 'merge')

        project_id = chapter['project_id']
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        current_state = project.get('narrative_state', {})

        if merge_strategy == 'replace':
            updated_state = state_update
            if library.current:
                events = _novel_utils._normalize_timeline_events(state_update.get('timeline'))
                updated_state = {**state_update, 'timeline': timeline_repo._normalize_chapter_events(chapter, events)}
        else:
            new_timeline = _novel_utils._normalize_timeline_events(state_update.get('timeline', []))

            merged_characters = current_state.get('character_states', [])
            new_characters = state_update.get('character_states', [])
            character_map = {c.get('name'): c for c in merged_characters}
            for nc in new_characters:
                character_map[nc.get('name')] = nc
            merged_characters = list(character_map.values())

            merged_foreshadowing = current_state.get('foreshadowing', [])
            new_foreshadowing = state_update.get('foreshadowing', [])
            foreshadowing_map = {f.get('id'): f for f in merged_foreshadowing}
            for nf in new_foreshadowing:
                foreshadowing_map[nf.get('id')] = nf
            merged_foreshadowing = list(foreshadowing_map.values())

            merged_relationships = {**current_state.get('relationships', {}), **state_update.get('relationships', {})}
            previous_events = _novel_utils._normalize_timeline_events(current_state.get('timeline'))
            if library.current:
                previous_events = [e for e in previous_events if not isinstance(e, dict) or e.get('chapter_id') != chapter_id]
                new_timeline = timeline_repo._normalize_chapter_events(chapter, new_timeline)
            merged_timeline = previous_events + new_timeline

            updated_state = {
                "character_states": merged_characters,
                "relationships": merged_relationships,
                "foreshadowing": merged_foreshadowing,
                "timeline": merged_timeline,
                "reader_known_facts": list(set(
                    current_state.get('reader_known_facts', []) + state_update.get('reader_known_facts', [])
                )),
                "world_state": {**current_state.get('world_state', {}), **state_update.get('world_state', {})}
            }

        checkpoint_paths = checkpoint_repo.save_narrative_state_checkpoint(
            project_id=project_id,
            chapter_id=chapter_id,
            before_state=current_state,
            update_state=state_update,
            after_state=updated_state,
            merge_strategy=merge_strategy,
        )

        project = project_repo.update_narrative_state(project_id, updated_state)
        if project.get('narrative_state') != updated_state:
            project['narrative_state'] = updated_state
            project_repo.save(project)

        chapter['narrative_state_confirmed'] = True
        chapter['confirmed_narrative_state'] = updated_state
        chapter['narrative_state_update'] = state_update
        chapter['narrative_state_checkpoint'] = checkpoint_paths
        chapter['status'] = ChapterStatus.COMPLETED.value
        chapter_repo.save(chapter)
        chapter_repo.save_structured_markdown(chapter_id, chapter)

        try:
            if library.current and merge_strategy == 'replace':
                timeline_repo.replace_state(project_id, [])
            incoming = _novel_utils._normalize_timeline_events(state_update.get('timeline'))
            if library.current:
                incoming = [e for e in updated_state['timeline']
                            if isinstance(e, dict) and e.get('chapter_id') == chapter_id]
            timeline_repo.append_chapter_events(project_id, chapter, incoming)
        except Exception as timeline_error:
            if library.current:
                raise
            logger.warning(f"长篇时间线数据库写入失败，已跳过: {timeline_error}")

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "narrative_state": project.get('narrative_state', {}),
                "checkpoint": checkpoint_paths,
            }
        })

    except Exception as e:
        logger.error(f"确认叙事状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/chapters', methods=['GET'])
def list_chapters(project_id: str):
    """列出项目的所有章节"""
    try:
        chapters = chapter_repo.list_by_project(project_id)
        chapters = [(reopen_chapter(c['chapter_id']) or c) if c.get('generation_task_id') else c
                    for c in chapters]

        return jsonify({
            "success": True,
            "data": chapters,
            "count": len(chapters)
        })

    except Exception as e:
        logger.error(f"列出章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/agent-log', methods=['GET'])
def get_chapter_agent_log(chapter_id: str):
    """获取章节生成的Agent日志"""
    try:
        from_line = request.args.get('from_line', 0, type=int)
        logs = chapter_repo.get_agent_logs(chapter_id, from_line=from_line)

        return jsonify({
            "success": True,
            "data": {
                "logs": logs,
                "total_lines": len(logs) + from_line,
                "from_line": from_line
            }
        })

    except Exception as e:
        logger.error(f"获取Agent日志失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/checkpoints', methods=['GET'])
def list_chapter_checkpoints(chapter_id: str):
    """列出章节所属项目的历史 checkpoint。"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_id = chapter.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "章节缺少项目ID"}), 400
        checkpoint_root = _novel_utils._checkpoint_root(project_id)
        current_checkpoint_id = _novel_utils._checkpoint_id_from_path(
            (chapter.get('narrative_state_checkpoint') or {}).get('manifest')
        )

        checkpoint_history = []
        for entry in library.paths(checkpoint_root):
            if not entry.name.startswith('manifest_') or not entry.name.endswith('.json'):
                continue

            try:
                with library.reader(str(entry)) as f:
                    manifest = json.load(f)
            except Exception:
                continue

            if not _novel_utils._is_manifest_for_chapter(manifest, chapter_id):
                continue

            checkpoint_history.append(_novel_utils._checkpoint_summary(manifest, str(entry), chapter))

        checkpoint_history.sort(
            key=lambda item: (item.get('created_at', ''), item.get('checkpoint_id', '')),
            reverse=True,
        )

        return jsonify({
            "success": True,
            "data": {
                "chapter_id": chapter_id,
                "project_id": project_id,
                "current_checkpoint_id": current_checkpoint_id,
                "checkpoints": checkpoint_history,
                "count": len(checkpoint_history),
            }
        })

    except Exception as e:
        logger.error(f"列出章节 checkpoint 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/checkpoint-diff', methods=['GET'])
def get_chapter_checkpoint_diff(chapter_id: str):
    """读取章节叙事状态写回 diff。

    安全约束：只读取章节自身 `narrative_state_checkpoint.diff` 记录的文件，
    不接受前端传入任意路径，避免路径穿越。
    """
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        checkpoint = chapter.get('narrative_state_checkpoint') or {}
        diff_path = checkpoint.get('diff')
        if not diff_path:
            return jsonify({"success": False, "error": "该章节没有状态写回 diff"}), 404

        project_id = chapter.get('project_id')
        checkpoint_root = _novel_utils._checkpoint_root(project_id)
        diff_abs = _novel_utils._resolve_checkpoint_path(diff_path, checkpoint_root)
        if not diff_abs:
            return jsonify({"success": False, "error": "非法 diff 路径"}), 400
        if not library.exists(diff_abs):
            return jsonify({"success": False, "error": "diff 文件不存在"}), 404

        with library.reader(diff_abs) as f:
            diff_content = f.read()

        return jsonify({
            "success": True,
            "data": {
                "chapter_id": chapter_id,
                "project_id": project_id,
                "diff": diff_content,
                "checkpoint": checkpoint,
            }
        })

    except Exception as e:
        logger.error(f"读取状态写回 diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/checkpoint-diff/<checkpoint_id>', methods=['GET'])
def get_chapter_checkpoint_diff_by_id(chapter_id: str, checkpoint_id: str):
    """按 checkpoint_id 读取章节历史 diff。"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_id = chapter.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "章节缺少项目ID"}), 400
        normalized_id, manifest, manifest_path = _novel_utils._load_checkpoint_manifest(project_id, checkpoint_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest_path or not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if not _novel_utils._is_manifest_for_chapter(manifest, chapter_id):
            return jsonify({"success": False, "error": "checkpoint 不属于该章节"}), 404

        checkpoint_root = _novel_utils._checkpoint_root(project_id)
        diff_path = _novel_utils._resolve_checkpoint_path(manifest.get('diff', ''), checkpoint_root)
        if not diff_path:
            return jsonify({"success": False, "error": "非法 diff 路径"}), 400
        if not library.exists(diff_path):
            return jsonify({"success": False, "error": "diff 文件不存在"}), 404

        with library.reader(diff_path) as f:
            diff_content = f.read()

        return jsonify({
            "success": True,
            "data": {
                "chapter_id": chapter_id,
                "project_id": project_id,
                "checkpoint_id": normalized_id,
                "diff": diff_content,
                "manifest": manifest,
                "checkpoint": _novel_utils._checkpoint_summary(manifest, manifest_path, chapter),
            }
        })

    except Exception as e:
        logger.error(f"读取历史 checkpoint diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/rollback-state', methods=['POST'])
@library.atomic_route
@_require_idle_chapter
def rollback_narrative_state(chapter_id: str):
    """兼容章节页旧入口：默认回滚到当前章节 checkpoint 的 before 状态。"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_id = chapter.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "章节缺少项目ID"}), 400

        checkpoint = chapter.get('narrative_state_checkpoint') or {}
        checkpoint_id = _novel_utils._checkpoint_id_from_path(checkpoint.get('manifest'))
        if not checkpoint_id:
            return jsonify({"success": False, "error": "该章节没有可回滚的 checkpoint"}), 404

        schema, error = parse_json_payload(ChapterRollbackStateRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        data.setdefault('target_version', 'before')
        from .checkpoints import rollback_project_checkpoint
        with current_app.test_request_context(json=data):
            return rollback_project_checkpoint(project_id, checkpoint_id)

    except Exception as e:
        logger.error(f"回滚叙事状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/download', methods=['GET'])
def download_chapter(chapter_id: str):
    """下载章节Markdown文件"""
    try:
        md_path = os.path.join(chapter_repo.chapter_dir(chapter_id), 'full_chapter.md')
        if not library.exists(md_path):
            chapter = chapter_repo.get(chapter_id)
            if chapter and chapter.get('draft_text'):
                chapter_repo.save_structured_markdown(chapter_id, chapter)
            else:
                return jsonify({"success": False, "error": "章节内容不存在"}), 404

        from io import BytesIO
        return send_file(
            BytesIO(library.read_text(md_path).encode('utf-8')),
            as_attachment=True,
            download_name=f"chapter_{chapter_id}.md"
        )

    except Exception as e:
        logger.error(f"下载章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/manuscript', methods=['GET'])
def manuscript(project_id):
    """Export only saved titles and prose, in chapter order."""
    from io import BytesIO
    import re
    project = project_repo.get(project_id)
    if not project:
        return jsonify(success=False, error=t('novel.recovery.noMatch')), 404
    fmt = request.args.get('format', 'txt')
    if fmt not in ('txt', 'md'):
        return jsonify(success=False, error=t('novel.recovery.format')), 400
    title = str(project.get('name') or t('novel.recovery.untitled')).strip()
    parts = [('# ' if fmt == 'md' else '') + title]
    for chapter in chapter_repo.list_by_project(project_id):
        body = chapter.get('draft_text', chapter.get('draft')) or ''
        # Regeneration keeps the published text until its replacement commits.
        if not body.strip():
            continue
        number = t('novel.recovery.chapter', n=chapter.get('chapter_number', ''))
        heading = (chapter.get('title') or '').strip()
        if not heading.startswith(number):
            heading = f'{number}  {heading}'.rstrip()
        parts.extend([('## ' if fmt == 'md' else '') + heading, body.strip('\r\n')])
    if len(parts) == 1:
        return jsonify(success=False, error=t('novel.recovery.noChapters')), 422
    encoding = 'utf-8-sig' if fmt == 'txt' else 'utf-8'
    content = ('\n\n'.join(parts) + '\n').encode(encoding)
    filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', title)[:80].strip(' .') or 'FateLoom'
    return send_file(BytesIO(content), as_attachment=True, download_name=f'{filename}.{fmt}',
                     mimetype='text/plain' if fmt == 'txt' else 'text/markdown')
