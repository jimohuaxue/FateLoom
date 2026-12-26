"""小说引擎 API 路由分片。"""

from datetime import datetime

from ... import writing_store as library
from ...chapter_usage import track
from .utils import *  # noqa: F403, F401
from . import utils as _novel_utils
from . import _compat_threading
from ...writing_store import locked as path_lock
from .recovery import (chapter_path, complete_stage, draft_path, fail_stage, reopen_chapter, reserve_stage,
                       settle_book, start_stage)
from .schemas import (
    ChapterChatRequest,
    GenerateChapterRequest,
    GenerateCharactersRequest,
    GenerateNarrativeConfigRequest,
    SimulateBranchRequest,
    model_to_payload,
    parse_json_payload,
)

@novel_bp.route('/project/<project_id>/characters/generate', methods=['POST'])
def generate_characters(project_id: str):
    """从图谱生成角色卡"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        graph_id = project.get('graph_id')
        if not graph_id:
            return jsonify({"success": False, "error": "请先构建知识图谱"}), 400

        schema, error = parse_json_payload(GenerateCharactersRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        task_manager = TaskManager()
        project, task_id, existing = reserve_stage(project_id, 'characters')
        if existing:
            return jsonify({"success": True, "data": {"project_id": project_id,
                            "task_id": task_id, "stage": existing, "reused": True}})

        current_locale = get_locale()

        def run_generate():
            set_locale(current_locale)
            try:
                task_manager.update_task(
                    task_id,
                    status=TaskStatus.PROCESSING,
                    progress=0,
                    message="正在从图谱读取实体并生成角色卡..."
                )

                from ...services.zep_entity_reader import ZepEntityReader
                reader = ZepEntityReader()
                entity_types = data.get('entity_types')
                filtered = reader.filter_defined_entities(
                    graph_id=graph_id,
                    defined_entity_types=entity_types,
                    enrich_with_edges=True
                )

                entities = []
                for node in filtered.entities:
                    entities.append({
                        "uuid": node.uuid,
                        "name": node.name,
                        "labels": list(node.labels) if hasattr(node, 'labels') else [],
                        "summary": node.summary or "",
                        "attributes": node.attributes or {}
                    })

                task_manager.update_task(
                    task_id,
                    progress=50,
                    message=f"已读取 {len(entities)} 个实体，正在生成角色卡..."
                )

                from ...services.novel_character_generator import NovelCharacterGenerator
                generator = NovelCharacterGenerator(graph_id=graph_id)
                characters = generator.generate_from_entities(
                    entities=entities,
                    style_config=project.get('style', {}),
                    novel_context=project.get('world', {}).get('background', '')
                )

                if not characters:
                    raise ValueError(t('novel.recovery.emptyCharacters'))
                complete_stage(project_id, 'characters', task_id, {
                    'characters': characters,
                    'status': NovelProjectStatus.CHARACTERS_GENERATED.value,
                }, result={
                    "project_id": project_id,
                    "characters_count": len(characters),
                    "characters": characters
                })

            except Exception as e:
                logger.error(f"角色卡生成失败: {str(e)}")
                fail_stage(project_id, 'characters', task_id, e)

        start_stage(_compat_threading(), run_generate, project_id, 'characters', task_id)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "status": "generating",
                "message": "角色卡生成任务已启动"
            }
        })

    except Exception as e:
        logger.error(f"启动角色卡生成失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/project/<project_id>/narrative-config/generate', methods=['POST'])
def generate_narrative_config(project_id: str):
    """生成叙事配置（异步任务）"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        characters = project.get('characters', [])

        schema, error = parse_json_payload(GenerateNarrativeConfigRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        chapter_number = data.get('chapter_number', 1)

        task_manager = TaskManager()
        project, task_id, existing = reserve_stage(project_id, 'config')
        if existing:
            return jsonify({"success": True, "data": {"project_id": project_id,
                            "task_id": task_id, "stage": existing, "reused": True}})

        current_locale = get_locale()

        def run_generate():
            set_locale(current_locale)
            try:
                task_manager.update_task(
                    task_id,
                    status=TaskStatus.PROCESSING,
                    progress=0,
                    message="正在生成叙事配置..."
                )

                from ...services.narrative_config_generator import NarrativeConfigGenerator
                generator = NarrativeConfigGenerator(
                    graph_id=project.get('graph_id', ''),
                    project_id=project_id
                )

                config_result = generator.generate_config(
                    project_id=project_id,
                    novel_requirement=project.get('simulation_requirement', ''),
                    characters=characters,
                    world=project.get('world', {}),
                    outline=project.get('outline', {}),
                    style=project.get('style', {}),
                    narrative_state=project.get('narrative_state', {}),
                    chapter_number=chapter_number,
                    chapter_request=data.get('chapter_request')
                )

                if not config_result.get('narrative_config'):
                    raise ValueError(t('novel.recovery.emptyConfig'))
                complete_stage(project_id, 'config', task_id, {
                    'narrative_config': config_result['narrative_config'],
                    'chapter_plan': config_result.get('chapter_plan', {}),
                    'characters_config': config_result.get('characters_config', []),
                    'status': NovelProjectStatus.CONFIG_GENERATED.value,
                }, result={
                    "project_id": project_id,
                    "narrative_config": config_result.get('narrative_config', {}),
                    "chapter_plan": config_result.get('chapter_plan', {}),
                    "characters_config": config_result.get('characters_config', []),
                    "generated_at": config_result.get('generated_at', '')
                })

            except Exception as e:
                logger.error(f"叙事配置生成失败: {str(e)}")
                fail_stage(project_id, 'config', task_id, e)

        start_stage(_compat_threading(), run_generate, project_id, 'config', task_id)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "status": "generating",
                "message": "叙事配置生成任务已启动"
            }
        })

    except Exception as e:
        logger.error(f"启动叙事配置生成失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/project/<project_id>/narrative-config', methods=['GET'])
def get_narrative_config(project_id: str):
    """获取叙事配置"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        config_generated = bool(project.get('narrative_config'))
        result = {
            "project_id": project_id,
            "config_generated": config_generated,
            "narrative_config": project.get('narrative_config', {}),
            "chapter_plan": project.get('chapter_plan', {}),
            "characters_config": project.get('characters_config', []),
        }

        if config_generated:
            nc = project.get('narrative_config', {})
            result["summary"] = {
                "total_chapters_planned": nc.get('pacing', {}).get('scene_count', 0),
                "pacing": nc.get('pacing', {}).get('overall_pace', '-'),
                "primary_conflict": nc.get('conflict_config', {}).get('primary_conflict_type', '-'),
                "ending_hook_type": nc.get('ending_hook', {}).get('type', '-'),
            }

        return jsonify({"success": True, "data": result})

    except Exception as e:
        logger.error(f"获取叙事配置失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


def _chapter_generation_response(project_id: str, chapter_id: str, chapter_number: int, task_id: str, message: str) -> dict:
    return {
        "project_id": project_id,
        "chapter_id": chapter_id,
        "chapter_number": chapter_number,
        "task_id": task_id,
        "status": "generating",
        "message": message,
    }


def _start_chapter_generation_task(
    *,
    project: dict,
    chapter: dict,
    chapter_request: dict,
    task_type: str = "chapter_generation",
    is_regeneration: bool = False,
) -> tuple[str, dict]:
    """启动章节生成/重生成异步任务。调用方负责创建或重置 chapter。"""
    project_id = project.get('project_id')
    graph_id = project.get('graph_id')
    chapter_id = chapter['chapter_id']
    chapter_number = int(chapter.get('chapter_number') or chapter_request.get('chapter_number') or 1)

    from ...services.chapter_agent import ChiefEditorAgent

    chapter_request = {
        **chapter_request,
        'chapter_number': chapter_number,
        'narrative_config': project.get('narrative_config', {}),
        'chapter_plan': project.get('chapter_plan', {}),
        'characters_config': project.get('characters_config', []),
    }

    task_manager = TaskManager()
    task_id = task_manager.create_task(
        task_type=task_type,
        metadata={
            "project_id": project_id,
            "chapter_id": chapter_id,
            "graph_id": graph_id,
            "is_regeneration": is_regeneration,
        }
    )

    current_locale = get_locale()

    def fail_generation(error):
        # Keep the last saved manuscript, not an empty replacement. Only the
        # owner of this attempt can release the generation lock.
        with path_lock(chapter_path(chapter_id)):
            current = chapter_repo.get(chapter_id)
            if current and current.get('generation_task_id') == task_id:
                current.update(status=ChapterStatus.FAILED.value, generation_task_id=None,
                               error=str(error), progress=0, progress_message='')
                chapter_repo.save(current)
                settle_book(project_id, chapter_id)
        task_manager.fail_task(task_id, str(error))

    def run_generation():
        set_locale(current_locale)
        task_manager.mark_task_active(task_id)
        try:
            # For SQL the worker acquires the store lock after the reservation
            # transaction ends. A rolled-back reservation must spend no tokens.
            if library.current and not task_manager.get_task(task_id):
                return
            task_manager.update_task(
                task_id,
                status=TaskStatus.PROCESSING,
                progress=0,
                message="总编正在规划章节..."
            )

            agent = ChiefEditorAgent(
                graph_id=graph_id,
                project_id=project_id,
                chapter_request=chapter_request,
            )

            def progress_callback(stage, progress, message, **kwargs):
                stage_weights = {
                    "planning": (0, 15),
                    "character_simulation": (15, 40),
                    "conflict_push": (40, 55),
                    "drafting": (55, 80),
                    "review": (80, 95),
                    "finalizing": (95, 100),
                }
                start, end = stage_weights.get(stage, (0, 100))
                current_progress = int(start + (end - start) * progress / 100)

                task_manager.update_task(
                    task_id,
                    progress=current_progress,
                    message=f"[{stage}] {message}",
                    progress_detail={
                        "current_stage": stage,
                        "stage_progress": progress,
                        **kwargs
                    }
                )

                current_chapter = chapter_repo.get(chapter_id)
                if current_chapter and current_chapter.get('generation_task_id') == task_id:
                    chapter_status_map = {
                        "planning": ChapterStatus.PLANNING.value,
                        "character_simulation": ChapterStatus.GENERATING.value,
                        "conflict_push": ChapterStatus.GENERATING.value,
                        "drafting": ChapterStatus.GENERATING.value,
                        "review": ChapterStatus.REVIEWING.value,
                        "finalizing": ChapterStatus.REVIEWING.value,
                    }
                    current_chapter['status'] = chapter_status_map.get(stage, current_chapter.get('status', ChapterStatus.CREATED.value))
                    current_chapter['progress'] = current_progress
                    current_chapter['progress_message'] = message
                    chapter_repo.save(current_chapter)

            with track(project_id, chapter_id, 'regenerate' if is_regeneration else 'generate'):
                result = agent.generate_chapter(
                    chapter_id=chapter_id,
                    progress_callback=progress_callback,
                )

            if not (result.get('draft_text') or '').strip():
                raise ValueError(t('novel.recovery.noChapters'))
            with path_lock(chapter_path(chapter_id)):
                owner = chapter_repo.get(chapter_id)
                if not owner or owner.get('generation_task_id') != task_id:
                    raise RuntimeError(t('novel.recovery.draftConflict'))
                result.update(
                    status=ChapterStatus.COMPLETED.value, progress=100, progress_message='章节生成完成',
                    generation_task_id=None, chapter_request=chapter_request, error=None,
                    word_count=len(result['draft_text']), narrative_state_confirmed=False,
                    confirmed_narrative_state=None, narrative_state_checkpoint=None,
                    narrative_state_writeback_status=None, narrative_state_rollback_source_checkpoint=None,
                    narrative_state_rollback_checkpoint=None,
                )
                result.pop('generation_failure', None)
                if is_regeneration:
                    result.update(regenerated_at=datetime.now().isoformat(), branches=None,
                                  regeneration_count=int(owner.get('regeneration_count') or 0) + 1)
                chapter_repo.save(result)
                try:
                    settle_book(project_id, chapter_id)
                except OSError as error:
                    logger.warning('Manuscript saved but project index update failed: %s', error)
                try:
                    chapter_repo.save_structured_markdown(chapter_id, result)
                except OSError as error:
                    logger.warning('Manuscript saved but Markdown update failed: %s', error)

            if result.get('author_preference_learning') and 'author_preference_learning' not in result.get('incomplete_steps', []):
                try:
                    project_repo.merge_author_preference_learning(
                        project_id=project_id,
                        learning=result.get('author_preference_learning') or {},
                        source_chapter_id=chapter_id,
                    )
                except Exception as pref_error:
                    logger.warning(f"作者偏好学习写入失败，已跳过: {pref_error}")

            task_manager.complete_task(
                task_id,
                result={
                    "chapter_id": chapter_id,
                    "project_id": project_id,
                    "status": "completed",
                    "is_regeneration": is_regeneration,
                    "incomplete_steps": result.get("incomplete_steps", []),
                }
            )

        except Exception as e:
            logger.error(f"章节生成失败: {str(e)}")
            logger.error(traceback.format_exc())
            fail_generation(e)
        finally:
            task_manager.mark_task_inactive(task_id)

    task_manager.mark_task_active(task_id)
    try:
        chapter.update(generation_task_id=task_id, status=ChapterStatus.CREATED.value,
                       progress=0, progress_message='', error=None)
        chapter.pop('generation_failure', None)
        chapter_repo.save(chapter)
        with path_lock(NovelProjectManager._get_project_meta_path(project_id)):
            current = project_repo.get(project_id)
            if not current:
                raise ValueError(t('novel.recovery.noMatch'))
            current['status'] = NovelProjectStatus.CHAPTER_GENERATING.value
            project_repo.save(current)
        _compat_threading().Thread(target=run_generation, daemon=True).start()
    except Exception as error:
        task_manager.mark_task_inactive(task_id)
        fail_generation(error)
        raise
    return task_id, chapter


@novel_bp.route('/chapter/generate', methods=['POST'])
@library.atomic_route
def generate_chapter():
    """生成章节（异步任务）"""
    try:
        schema, error = parse_json_payload(GenerateChapterRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        project_id = data.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400

        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        if not project.get('narrative_config'):
            return jsonify({"success": False, "error": "请先生成叙事配置"}), 400

        chapter_number = _novel_utils._normalize_generation_chapter_number(
            project_id=project_id,
            requested_number=data.get('chapter_number'),
            allow_existing_chapter_number=bool(data.get('allow_existing_chapter_number')),
        )
        raw_chapter_request = data.get('chapter_request') or {}
        chapter_request = {
            **raw_chapter_request,
            "chapter_number": chapter_number,
        }

        chapter = chapter_repo.create(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_request=chapter_request
        )

        task_id, chapter = _start_chapter_generation_task(
            project=project,
            chapter=chapter,
            chapter_request=chapter_request,
        )

        return jsonify({
            "success": True,
            "data": _chapter_generation_response(
                project_id=project_id,
                chapter_id=chapter['chapter_id'],
                chapter_number=chapter_number,
                task_id=task_id,
                message="章节生成任务已启动",
            )
        })

    except Exception as e:
        logger.error(f"启动章节生成失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/chapter/<chapter_id>/regenerate', methods=['POST'])
@library.atomic_route
def regenerate_chapter(chapter_id: str):
    """原地重新生成章节：保留 chapter_id 和章节号，先快照当前正文，再重跑生成。"""
    with path_lock(chapter_path(chapter_id)):
        return _regenerate_locked(chapter_id)


def _regenerate_locked(chapter_id):
    try:
        chapter = reopen_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        if library.exists(draft_path(chapter_id)):
            return jsonify(success=False, error=t('novel.recovery.draftConflict')), 409

        if chapter.get('generation_task_id'):
            return jsonify({
                "success": False,
                "error": "章节仍在生成中，请等待任务结束后再重新生成"
            }), 409

        project_id = chapter.get('project_id')
        project = project_repo.get(project_id) if project_id else None
        if not project:
            return jsonify({"success": False, "error": "章节所属项目不存在"}), 404

        if not project.get('narrative_config'):
            return jsonify({"success": False, "error": "请先生成叙事配置"}), 400

        if chapter.get('narrative_state_confirmed'):
            return jsonify({
                "success": False,
                "error": "该章节叙事状态已写回。请先回滚状态，再重新生成本章。"
            }), 409

        raw_data = request.get_json(silent=True) or {}
        # Compare under the chapter lock before taking a snapshot or starting a worker.
        # Older clients omitted this field. An explicit null is not a valid revision.
        if 'base_updated_at' in raw_data and (not raw_data['base_updated_at'] or
                                              raw_data['base_updated_at'] != chapter.get('updated_at')):
            return jsonify(success=False, error=t('novel.recovery.draftConflict')), 409
        schema, error = parse_json_payload(GenerateChapterRequest, {
            **raw_data,
            "project_id": project_id,
            "chapter_number": chapter.get('chapter_number'),
            "allow_existing_chapter_number": True,
            "chapter_request": raw_data.get('chapter_request') or chapter.get('chapter_request') or {},
        })
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        chapter_number = int(chapter.get('chapter_number') or data.get('chapter_number') or 1)
        raw_chapter_request = data.get('chapter_request') or chapter.get('chapter_request') or {}
        chapter_request = {
            **raw_chapter_request,
            "chapter_number": chapter_number,
        }

        if chapter.get('draft_text') or chapter.get('title') or chapter.get('summary'):
            chapter_repo.save_version(chapter_id, reason=raw_data.get('version_reason') or 'before chapter regeneration')

        task_id, chapter = _start_chapter_generation_task(
            project=project,
            chapter=chapter,
            chapter_request=chapter_request,
            task_type="chapter_regeneration",
            is_regeneration=True,
        )

        return jsonify({
            "success": True,
            "data": _chapter_generation_response(
                project_id=project_id,
                chapter_id=chapter_id,
                chapter_number=chapter_number,
                task_id=task_id,
                message="章节重新生成任务已启动",
            )
        })

    except Exception as e:
        logger.error(f"启动章节重新生成失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/chapter/chat', methods=['POST'])
def chat_with_chapter_agent():
    """与总编Agent对话（深度交互）"""
    try:
        raw_data = request.get_json(silent=True) or {}
        if 'history' not in raw_data and 'chat_history' in raw_data:
            raw_data = {**raw_data, 'history': raw_data.get('chat_history') or []}
        schema, error = parse_json_payload(ChapterChatRequest, raw_data)
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        project_id = data.get('project_id')
        chapter_id = data.get('chapter_id')
        message = data.get('message')
        chat_history = data.get('history', [])
        agent_type = raw_data.get('agent_type', 'chief_editor')

        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400
        if not message:
            return jsonify({"success": False, "error": "缺少消息内容"}), 400

        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        graph_id = project.get('graph_id')
        if not graph_id:
            return jsonify({"success": False, "error": "请先构建知识图谱"}), 400

        from ...services.chapter_agent import ChiefEditorAgent

        chapter = chapter_repo.get(chapter_id) if chapter_id else None
        if not chapter or chapter.get('project_id') != project_id:
            return jsonify(success=False, error=t('novel.recovery.chapterMissing')), 404
        chapter_context = chapter.get('confirmed_narrative_state') or chapter.get('narrative_state_update')

        agent = ChiefEditorAgent(
            graph_id=graph_id,
            project_id=project_id,
            chapter_request={'chapter_number': chapter['chapter_number'] + 1},
        )

        if chapter_context:
            agent.narrative_state = chapter_context

        with track(project_id, chapter_id, 'chat'):
            result = agent.chat(
                message=message,
                chat_history=chat_history,
                agent_type=agent_type,
            )

        return jsonify({
            "success": True,
            "data": result
        })

    except Exception as e:
        logger.error(f"对话失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/simulate', methods=['POST'])
def simulate_branch():
    """剧情推演（§6.3 推演级输入）- 模拟剧情分支"""
    try:
        schema, error = parse_json_payload(SimulateBranchRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        project_id = data.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400

        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        chapter_id = data.get('chapter_id')
        chapter = chapter_repo.get(chapter_id) if chapter_id else None
        if chapter_id and (not chapter or chapter.get('project_id') != project_id):
            return jsonify(success=False, error=t('novel.recovery.chapterMissing')), 404

        simulation_request = {
            "question": data.get("question", ""),
            "current_state": data.get("current_state", {}),
            "variables_to_inject": data.get("variables_to_inject", []),
            "simulation_rounds": data.get("simulation_rounds", 3),
            "output_mode": data.get("output_mode", "branch_tree"),
        }

        task_manager = TaskManager()
        task_id = task_manager.create_task(
            task_type="branch_simulation",
            metadata={"project_id": project_id}
        )

        current_locale = get_locale()

        def run_simulation():
            set_locale(current_locale)
            try:
                task_manager.update_task(
                    task_id,
                    status=TaskStatus.PROCESSING,
                    progress=0,
                    message="正在推演剧情分支..."
                )

                from ...services.chapter_agent import ChiefEditorAgent

                agent = ChiefEditorAgent(
                    graph_id=project.get('graph_id', ''),
                    project_id=project_id,
                    chapter_request={'chapter_number': chapter['chapter_number'] + 1} if chapter else {},
                )

                if simulation_request.get('current_state'):
                    agent.narrative_state = simulation_request.get('current_state')

                with track(project_id, chapter_id, 'branch'):
                    result = agent.simulate_branch(simulation_request=simulation_request)

                task_manager.complete_task(
                    task_id,
                    result=result
                )

            except Exception as e:
                logger.error(f"剧情推演失败: {str(e)}")
                task_manager.fail_task(task_id, str(e))

        thread = _compat_threading().Thread(target=run_simulation, daemon=True)
        thread.start()

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "status": "simulating",
                "message": "剧情推演任务已启动"
            }
        })

    except Exception as e:
        logger.error(f"启动剧情推演失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500