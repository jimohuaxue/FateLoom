"""小说引擎 API 路由分片。"""

from ... import writing_store as library
from .utils import *  # noqa: F403, F401
from . import utils as _novel_utils
from . import _compat_threading
from .recovery import complete_stage, fail_stage, reopen_project, reserve_stage, start_stage
from .schemas import (
    CharacterReviewRollbackRequest,
    NovelProjectCreateRequest,
    NovelProjectUpdateRequest,
    model_to_payload,
    parse_json_payload,
)

@novel_bp.route('/project', methods=['POST'])
@library.atomic_route
def create_novel_project():
    """创建新的小说项目"""
    try:
        schema, error = parse_json_payload(NovelProjectCreateRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)

        project = project_repo.create(
            name=data.get('name', 'Unnamed Novel'),
            genre=data.get('genre', ''),
            core_hook=data.get('core_hook') or data.get('hook', ''),
            theme=data.get('theme', ''),
        )

        if data.get('simulation_requirement'):
            project['simulation_requirement'] = data['simulation_requirement']
            project_repo.save(project)

        if data.get('world'):
            project = project_repo.update_world(project['project_id'], data['world'])
        if data.get('characters'):
            project = project_repo.update_characters(project['project_id'], data['characters'])
        if data.get('outline'):
            project = project_repo.update_outline(project['project_id'], data['outline'])
        if data.get('style'):
            project = project_repo.update_style(project['project_id'], data['style'])

        return jsonify({
            "success": True,
            "data": project
        })

    except Exception as e:
        logger.error(f"创建小说项目失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/project/<project_id>', methods=['GET'])
def get_novel_project(project_id: str):
    """获取小说项目详情"""
    try:
        project = reopen_project(project_id)

        if not project:
            return jsonify({
                "success": False,
                "error": f"小说项目 {project_id} 不存在"
            }), 404

        return jsonify({
            "success": True,
            "data": project
        })

    except Exception as e:
        logger.error(f"获取小说项目失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/project/<project_id>', methods=['PUT'])
@library.atomic_route
def update_novel_project(project_id: str):
    """更新小说项目（世界观、角色、大纲、风格等）"""
    try:
        schema, error = parse_json_payload(NovelProjectUpdateRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        project = project_repo.get(project_id)

        if not project:
            return jsonify({
                "success": False,
                "error": f"小说项目 {project_id} 不存在"
            }), 404

        if 'world' in data:
            project = project_repo.update_world(project_id, data['world'])
        if 'characters' in data:
            before_characters = project.get('characters') or []
            project = project_repo.update_characters(project_id, data['characters'])
            after_characters = project.get('characters') or []
            if before_characters != after_characters:
                review_manifest = _novel_utils._save_character_review_checkpoint(
                    project_id=project_id,
                    before_characters=before_characters,
                    after_characters=after_characters,
                    reason=data.get('character_review_reason') or 'manual character review',
                    operation='manual_review',
                )
                project['latest_character_review'] = _novel_utils._character_review_summary(
                    review_manifest,
                    review_manifest.get('review_id', ''),
                )
                project_repo.save(project)
        if 'outline' in data:
            project = project_repo.update_outline(project_id, data['outline'])
        if 'style' in data:
            project = project_repo.update_style(project_id, data['style'])

        return jsonify({
            "success": True,
            "data": project
        })

    except Exception as e:
        logger.error(f"更新小说项目失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/project/<project_id>/characters/reviews', methods=['GET'])
def list_character_reviews(project_id: str):
    """列出角色卡人工复核历史。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        reviews = _novel_utils._list_character_review_summaries(project_id)
        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "reviews_count": len(reviews),
                "reviews": reviews,
            }
        })

    except Exception as e:
        logger.error(f"列出角色复核历史失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/characters/review/<review_id>', methods=['GET'])
def get_character_review(project_id: str, review_id: str):
    """读取角色卡复核历史 manifest 和可选 before/after 内容。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        normalized_id, manifest, manifest_path = _novel_utils._load_character_review_manifest(project_id, review_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 review id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "角色复核历史不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "角色复核历史不属于该项目"}), 404

        include_state = request.args.get('include_state', 'false').lower() == 'true'
        data = {
            "project_id": project_id,
            "review_id": normalized_id,
            "review": _novel_utils._character_review_summary(manifest, manifest_path),
            "manifest": manifest,
        }
        if include_state:
            root = _novel_utils._character_review_root(project_id)
            states = {}
            for version in ('before', 'after'):
                path = _novel_utils._resolve_character_review_path(manifest.get(version, ''), root)
                if path and library.exists(path):
                    states[version] = _novel_utils._read_json_value(path)
            data['states'] = states

        return jsonify({"success": True, "data": data})

    except Exception as e:
        logger.error(f"读取角色复核历史失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/characters/review/<review_id>/diff', methods=['GET'])
def get_character_review_diff(project_id: str, review_id: str):
    """读取角色卡复核历史 diff。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        normalized_id, manifest, manifest_path = _novel_utils._load_character_review_manifest(project_id, review_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 review id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "角色复核历史不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "角色复核历史不属于该项目"}), 404

        root = _novel_utils._character_review_root(project_id)
        diff_path = _novel_utils._resolve_character_review_path(manifest.get('diff', ''), root)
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
                "review_id": normalized_id,
                "diff": diff_content,
                "diff_stats": _novel_utils._diff_stats(diff_content),
                "manifest": manifest,
                "review": _novel_utils._character_review_summary(manifest, manifest_path),
            }
        })

    except Exception as e:
        logger.error(f"读取角色复核 diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/characters/review/<review_id>/rollback', methods=['POST'])
@library.atomic_route
def rollback_character_review(project_id: str, review_id: str):
    """回滚角色卡到某次复核历史的 before/after。"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        schema, error = parse_json_payload(CharacterReviewRollbackRequest, request.get_json(silent=True) or {})
        if error:
            return jsonify(error), 400
        data = model_to_payload(schema)
        target_version = data.get('target_version') or 'before'

        normalized_id, manifest, manifest_path = _novel_utils._load_character_review_manifest(project_id, review_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 review id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "角色复核历史不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "角色复核历史不属于该项目"}), 404

        root = _novel_utils._character_review_root(project_id)
        target_path = _novel_utils._resolve_character_review_path(manifest.get(target_version, ''), root)
        if not target_path or not library.exists(target_path):
            return jsonify({"success": False, "error": f"角色复核历史缺少 {target_version} 版本"}), 404

        target_characters = _novel_utils._read_json_value(target_path)
        if not isinstance(target_characters, list):
            return jsonify({"success": False, "error": "目标角色卡版本格式非法"}), 400

        current_characters = project.get('characters') or []
        rollback_manifest = _novel_utils._save_character_review_checkpoint(
            project_id=project_id,
            before_characters=current_characters,
            after_characters=target_characters,
            reason=data.get('reason') or f"rollback to {normalized_id}/{target_version}",
            operation='rollback',
        )

        project = project_repo.update_characters(project_id, target_characters)
        project['latest_character_review'] = _novel_utils._character_review_summary(
            rollback_manifest,
            rollback_manifest.get('review_id', ''),
        )
        project['character_review_rollback_source'] = {
            "review_id": normalized_id,
            "target_version": target_version,
            "source_review": _novel_utils._character_review_summary(manifest, manifest_path),
        }
        project_repo.save(project)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "review_id": normalized_id,
                "target_version": target_version,
                "characters": project.get('characters') or [],
                "rollback_review": _novel_utils._character_review_summary(
                    rollback_manifest,
                    rollback_manifest.get('review_id', ''),
                ),
                "status": "rolled_back",
            }
        })

    except Exception as e:
        logger.error(f"角色复核回滚失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/list', methods=['GET'])
def list_novel_projects():
    """列出所有小说项目"""
    try:
        limit = max(1, min(100, request.args.get('limit', 50, type=int)))
        offset = max(0, request.args.get('offset', 0, type=int))
        summary = request.args.get('summary') == '1'
        page = project_repo.search(request.args.get('q', ''), offset, limit, library=summary)
        if summary:
            # Do not send full plots, characters, or model output for library tiles.
            fields = ('project_id', 'name', 'genre', 'core_hook', 'theme', 'created_at', 'updated_at', 'status')
            page['data'] = [dict(
                {key: p.get(key) for key in fields},
                chapters_count=p['chapters_count'],
                can_continue=bool(p.get('narrative_config')) and not p.get('task_failure') and not any(
                    p.get(field) for field in ('graph_build_task_id', 'character_generation_task_id', 'narrative_config_task_id')),
            ) for p in page['data']]
        return jsonify(success=True, **page)

    except Exception as e:
        logger.error(f"列出小说项目失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@novel_bp.route('/project/<project_id>', methods=['DELETE'])
@library.atomic_route
def delete_novel_project(project_id: str):
    """删除小说项目"""
    try:
        success = project_repo.delete(project_id)

        if not success:
            return jsonify({
                "success": False,
                "error": f"小说项目 {project_id} 不存在"
            }), 404

        return jsonify({
            "success": True,
            "message": f"小说项目 {project_id} 已删除"
        })

    except Exception as e:
        logger.error(f"删除小说项目失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@novel_bp.route('/project/<project_id>/upload', methods=['POST'])
@library.atomic_route
def upload_novel_materials(project_id: str):
    """上传小说材料文件到项目"""
    try:
        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400

        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        uploaded_files = request.files.getlist('files')
        if not uploaded_files or all(not f.filename for f in uploaded_files):
            return jsonify({"success": False, "error": "请上传文件"}), 400

        document_texts = []
        all_text = project_repo.get_extracted_text(project_id) or ""

        for file in uploaded_files:
            if file and file.filename:
                ext = os.path.splitext(file.filename)[1].lower().lstrip('.')
                if ext not in Config.ALLOWED_EXTENSIONS:
                    continue

                file_info = project_repo.save_file_to_project(project_id, file, file.filename)
                project['files'].append({
                    "filename": file_info["original_filename"],
                    "saved_filename": file_info["saved_filename"],
                    "size": file_info["size"]
                })

                text = FileParser.extract_text(file_info["path"])
                text = TextProcessor.preprocess_text(text)
                document_texts.append(text)
                all_text += f"\n\n=== {file_info['original_filename']} ===\n{text}"

        if not document_texts:
            return jsonify({"success": False, "error": "未找到可处理的有效文件，请上传 PDF / MD / TXT / MARKDOWN 材料"}), 400

        if document_texts:
            project_repo.save_extracted_text(project_id, all_text)
            project['total_text_length'] = len(all_text)
            project_repo.save(project)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "files": project['files'],
                "total_text_length": project['total_text_length']
            }
        })

    except Exception as e:
        logger.error(f"上传小说材料失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/project/<project_id>/build-graph', methods=['POST'])
def build_novel_graph(project_id: str):
    """为小说项目生成本体并构建知识图谱（异步任务）"""
    try:
        project = project_repo.get(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        extracted_text_path = os.path.join(
            project_repo.project_dir(project_id), 'extracted_text.txt'
        )
        if not library.exists(extracted_text_path):
            return jsonify({"success": False, "error": "请先上传小说材料"}), 400

        from ...models.task import TaskManager, TaskStatus
        task_manager = TaskManager()
        project, task_id, existing = reserve_stage(project_id, 'graph')
        if existing:
            return jsonify({"success": True, "data": {"project_id": project_id,
                            "task_id": task_id, "stage": existing, "reused": True}})

        current_locale = get_locale()

        def run_build():
            set_locale(current_locale)
            try:
                task_manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=0,
                                         message="正在分析小说材料，生成本体定义...")

                with library.reader(extracted_text_path) as f:
                    all_text = f.read()

                chunks = [chunk.strip() for chunk in all_text.split('===') if chunk.strip() and len(chunk.strip()) > 50]
                if not chunks:
                    chunks = [all_text]

                novel_requirement = project.get('simulation_requirement', '') or \
                    f"类型: {project.get('genre', '小说')}, 核心卖点: {project.get('core_hook', '')}, 主题: {project.get('theme', '')}"

                generator = OntologyGenerator()
                ontology = generator.generate_novel(
                    document_texts=chunks,
                    novel_requirement=novel_requirement,
                )

                entity_count = len(ontology.get("entity_types", []))
                edge_count = len(ontology.get("edge_types", []))
                task_manager.update_task(task_id, progress=30,
                                         message=f"本体生成完成: {entity_count} 个实体类型, {edge_count} 个关系类型")

                project['ontology'] = {
                    "entity_types": ontology.get("entity_types", []),
                    "edge_types": ontology.get("edge_types", [])
                }
                task_manager.update_task(task_id, progress=40, message="正在创建本地知识图谱...")

                graph_name = f"小说-{project.get('name', project_id)}"
                builder = GraphBuilderService()
                graph_id = builder.create_graph(name=graph_name)
                task_manager.update_task(task_id, progress=50, message=f"本地图谱已创建: {graph_id}")

                task_manager.update_task(task_id, progress=60, message="正在设置本体定义...")
                builder.set_ontology(graph_id, ontology)

                task_manager.update_task(task_id, progress=70, message="正在将文本添加到图谱...")
                chunk_size = 500
                chunk_overlap = 50
                text_chunks = TextProcessor.split_text(all_text, chunk_size=chunk_size, overlap=chunk_overlap)

                batch_messages = []
                for i, chunk in enumerate(text_chunks):
                    batch_messages.append({
                        "content": chunk,
                        "metadata": {"source": f"novel_{project_id}", "chunk_index": i}
                    })

                if batch_messages:
                    task_manager.update_task(task_id, progress=80,
                                             message=f"正在添加 {len(batch_messages)} 个文本块到本地图谱...")
                    builder.add_text_batches(graph_id, text_chunks, batch_size=10)

                task_manager.update_task(task_id, progress=90, message="本地图谱处理完成，正在统计...")

                graph_data = builder.get_graph_data(graph_id)
                node_count = graph_data.get('node_count', 0) if isinstance(graph_data, dict) else 0
                edge_count_g = graph_data.get('edge_count', 0) if isinstance(graph_data, dict) else 0

                complete_stage(project_id, 'graph', task_id, {
                    'ontology': project['ontology'], 'graph_id': graph_id,
                    'status': NovelProjectStatus.GRAPH_COMPLETED.value,
                }, result={
                    "project_id": project_id,
                    "graph_id": graph_id,
                    "nodes": node_count,
                    "edges": edge_count_g,
                    "ontology": project['ontology']
                })

            except Exception as e:
                logger.error(f"小说图谱构建失败: {str(e)}")
                logger.error(traceback.format_exc())
                fail_stage(project_id, 'graph', task_id, e)

        start_stage(_compat_threading(), run_build, project_id, 'graph', task_id)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "task_id": task_id,
                "status": "building",
                "message": "小说知识图谱构建任务已启动"
            }
        })

    except Exception as e:
        logger.error(f"启动小说图谱构建失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500
