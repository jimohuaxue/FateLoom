"""小说引擎 API 路由分片。"""

from datetime import datetime

from .utils import *  # noqa: F403, F401
from . import utils as _novel_utils
from . import _compat_threading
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
        task_id = task_manager.create_task(
            task_type="character_generation",
            metadata={"project_id": project_id, "graph_id": graph_id}
        )

        project['character_generation_task_id'] = task_id
        project_repo.save(project)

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

                project_update = project_repo.update_characters(project_id, characters)
                project_repo.save({
                    **project,
                    'characters': characters,
                    'character_generation_task_id': None,
                    'status': NovelProjectStatus.CHARACTERS_GENERATED.value
                })

                task_manager.complete_task(
                    task_id,
                    result={
                        "project_id": project_id,
                        "characters_count": len(characters),
                        "characters": characters
                    }
                )

            except Exception as e:
                logger.error(f"角色卡生成失败: {str(e)}")
                task_manager.fail_task(task_id, str(e))

                project_update = project_repo.get(project_id)
                if project_update:
                    project_update['character_generation_task_id'] = None
                    project_update['status'] = NovelProjectStatus.FAILED.value
                    project_repo.save(project_update)

        thread = _compat_threading().Thread(target=run_generate, daemon=True)
        thread.start()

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
        task_id = task_manager.create_task(
            task_type="narrative_config_generation",
            metadata={"project_id": project_id}
        )

        project['narrative_config_task_id'] = task_id
        project_repo.save(project)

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

                # 保存叙事配置到项目
                project['narrative_config'] = config_result.get('narrative_config', {})
                project['chapter_plan'] = config_result.get('chapter_plan', {})
                project['characters_config'] = config_result.get('characters_config', [])
                project['narrative_config_task_id'] = None
                project['status'] = NovelProjectStatus.CONFIG_GENERATED.value
                project_repo.save(project)

                task_manager.complete_task(
                    task_id,
                    result={
                        "project_id": project_id,
                        "narrative_config": config_result.get('narrative_config', {}),
                        "chapter_plan": config_result.get('chapter_plan', {}),
                        "characters_config": config_result.get('characters_config', []),
                        "generated_at": config_result.get('generated_at', '')
                    }
                )

            except Exception as e:
                logger.error(f"叙事配置生成失败: {str(e)}")
                task_manager.fail_task(task_id, str(e))

                project_update = project_repo.get(project_id)
                if project_update:
                    project_update['narrative_config_task_id'] = None
                    project_update['status'] = NovelProjectStatus.FAILED.value
                    project_repo.save(project_update)

        thread = _compat_threading().Thread(target=run_generate, daemon=True)
        thread.start()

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


def _reset_chapter_for_generation(chapter: dict, chapter_request: dict, task_id: str, *, is_regeneration: bool = False) -> dict:
    """把章节记录重置为可重新生成状态；正文快照由调用方先保存。"""
    preserved = {
        "chapter_id": chapter.get("chapter_id"),
        "project_id": chapter.get("project_id"),
        "chapter_number": chapter.get("chapter_number"),
        "created_at": chapter.get("created_at"),
    }
    chapter.update({
        **preserved,
        "status": ChapterStatus.CREATED.value,
        "chapter_request": chapter_request,
        "planning": None,
        "chief_editor_output": None,
        "character_outputs": [],
        "conflict_output": None,
        "worldview_check": None,
        "foreshadowing_check": None,
        "timeline_check": None,
        "knowledge_permission_check": None,
        "style_polish": None,
        "character_arc_check": None,
        "reader_experience_check": None,
        "author_preference_learning": None,
        "title": "",
        "summary": "",
        "scenes": [],
        "draft_text": "",
        "word_count": 0,
        "new_information": [],
        "character_state_changes": [],
        "foreshadowing_changes": [],
        "next_chapter_hook": "",
        "narrative_state_update": None,
        "narrative_state_confirmed": False,
        "confirmed_narrative_state": None,
        "narrative_state_checkpoint": None,
        "narrative_state_writeback_status": None,
        "narrative_state_rollback_source_checkpoint": None,
        "narrative_state_rollback_checkpoint": None,
        "progress": 0,
        "progress_message": "",
        "branches": None,
        "error": None,
        "generation_task_id": task_id,
    })
    if is_regeneration:
        chapter["regenerated_at"] = datetime.now().isoformat()
        chapter["regeneration_count"] = int(chapter.get("regeneration_count") or 0) + 1
    return chapter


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

    project_repo.save({
        **project,
        'status': NovelProjectStatus.CHAPTER_GENERATING.value
    })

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

    chapter['generation_task_id'] = task_id
    chapter['status'] = ChapterStatus.CREATED.value
    chapter_repo.save(chapter)

    from ...services.chapter_agent import ChiefEditorAgent

    current_locale = get_locale()

    def run_generation():
        set_locale(current_locale)
        task_manager.mark_task_active(task_id)
        try:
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

            # 将已生成的叙事配置写入当前章节上下文，确保章节生成阶段消费规划结果
            current_chapter = chapter_repo.get(chapter_id)
            if current_chapter:
                current_chapter['chapter_request'] = {
                    **current_chapter.get('chapter_request', {}),
                    'chapter_number': chapter_number,
                    'narrative_config': project.get('narrative_config', {}),
                    'chapter_plan': project.get('chapter_plan', {}),
                    'characters_config': project.get('characters_config', []),
                }
                chapter_repo.save(current_chapter)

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
                if current_chapter:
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

            result = agent.generate_chapter(
                chapter_id=chapter_id,
                progress_callback=progress_callback,
            )

            if result.get('author_preference_learning'):
                try:
                    project_repo.merge_author_preference_learning(
                        project_id=project_id,
                        learning=result.get('author_preference_learning') or {},
                        source_chapter_id=chapter_id,
                    )
                except Exception as pref_error:
                    logger.warning(f"作者偏好学习写入失败，已跳过: {pref_error}")

            # 重生成只替换章节草案与建议写回，不自动确认项目叙事状态。
            result['generation_task_id'] = task_id
            result['narrative_state_confirmed'] = False
            result['confirmed_narrative_state'] = None
            result['narrative_state_checkpoint'] = None
            result['narrative_state_writeback_status'] = None
            if is_regeneration:
                result['regenerated_at'] = datetime.now().isoformat()
                result['regeneration_count'] = int(result.get('regeneration_count') or chapter.get('regeneration_count') or 0)

            chapter_repo.save(result)
            chapter_repo.save_structured_markdown(chapter_id, result)

            project_update = project_repo.get(project_id)
            if project_update:
                chapters = project_update.get('chapters', [])
                if chapter_id not in chapters:
                    chapters.append(chapter_id)
                project_update['chapters'] = chapters
                project_update['status'] = NovelProjectStatus.READY.value
                project_repo.save(project_update)

            final_chapter = chapter_repo.get(chapter_id)
            if final_chapter:
                final_chapter['status'] = ChapterStatus.COMPLETED.value
                final_chapter['progress'] = 100
                final_chapter['progress_message'] = '章节生成完成'
                final_chapter['generation_task_id'] = None
                final_chapter['narrative_state_confirmed'] = False
                final_chapter['confirmed_narrative_state'] = None
                final_chapter['narrative_state_checkpoint'] = None
                final_chapter['narrative_state_writeback_status'] = None
                chapter_repo.save(final_chapter)
                chapter_repo.save_structured_markdown(chapter_id, final_chapter)

            task_manager.complete_task(
                task_id,
                result={
                    "chapter_id": chapter_id,
                    "project_id": project_id,
                    "status": "completed",
                    "is_regeneration": is_regeneration,
                }
            )

        except Exception as e:
            logger.error(f"章节生成失败: {str(e)}")
            logger.error(traceback.format_exc())
            task_manager.fail_task(task_id, str(e))

            failed_chapter = chapter_repo.get(chapter_id) or chapter
            if failed_chapter is not None:
                failed_chapter['status'] = ChapterStatus.FAILED.value
                failed_chapter['generation_task_id'] = None
                failed_chapter['error'] = str(e)
                chapter_repo.save(failed_chapter)

            project_update = project_repo.get(project_id)
            if project_update:
                project_update['status'] = NovelProjectStatus.READY.value
                project_repo.save(project_update)
        finally:
            task_manager.mark_task_inactive(task_id)

    thread = _compat_threading().Thread(target=run_generation, daemon=True)
    task_manager.mark_task_active(task_id)
    try:
        thread.start()
    except Exception:
        task_manager.mark_task_inactive(task_id)
        raise
    return task_id, chapter


@novel_bp.route('/chapter/generate', methods=['POST'])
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
def regenerate_chapter(chapter_id: str):
    """原地重新生成章节：保留 chapter_id 和章节号，先快照当前正文，再重跑生成。"""
    try:
        chapter = chapter_repo.get(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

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

        chapter = _reset_chapter_for_generation(chapter, chapter_request, task_id="", is_regeneration=True)
        chapter_repo.save(chapter)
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

        chapter_context = None
        if chapter_id:
            chapter = chapter_repo.get(chapter_id)
            if chapter:
                chapter_context = chapter.get('confirmed_narrative_state') or chapter.get('narrative_state_update')

        agent = ChiefEditorAgent(
            graph_id=graph_id,
            project_id=project_id,
            chapter_request={},
        )

        if chapter_context:
            agent.narrative_state = chapter_context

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
                    chapter_request={},
                )

                if simulation_request.get('current_state'):
                    agent.narrative_state = simulation_request.get('current_state')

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
