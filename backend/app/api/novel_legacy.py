"""
小说引擎API路由
提供小说项目管理、角色生成、章节生成、叙事状态更新等接口
"""

import os
import json
import traceback
import threading
import difflib
from datetime import datetime
from flask import request, jsonify, send_file, current_app

from . import graph_bp, simulation_bp, report_bp, novel_bp

from ..config import Config
from ..models.novel_project import NovelProjectManager, NovelProjectStatus
from ..models.chapter import ChapterManager, ChapterStatus
from ..models.task import TaskManager, TaskStatus
from ..services.ontology_generator import OntologyGenerator
from ..services.graph_builder import GraphBuilderService
from ..services.text_processor import TextProcessor
from ..utils.file_parser import FileParser
from ..utils.logger import get_logger
from ..utils.locale import t, get_locale, set_locale
from ..utils.llm_client import LLMClient

logger = get_logger('fateloom.api.novel')


def _checkpoint_root(project_id: str) -> str:
    """获取项目 checkpoint 根目录的绝对路径。"""
    return os.path.realpath(
        os.path.join(NovelProjectManager._get_state_dir(project_id), 'checkpoints')
    )


def _resolve_checkpoint_path(path: str, checkpoint_root: str) -> str | None:
    """将 checkpoint 内文件路径解析为绝对路径，并限制在 checkpoint 根目录内。"""
    if not path:
        return None

    candidate = path if os.path.isabs(path) else os.path.join(checkpoint_root, path)
    candidate_abs = os.path.realpath(candidate)
    root_abs = os.path.realpath(checkpoint_root)

    try:
        if os.path.commonpath([root_abs, candidate_abs]) != root_abs:
            return None
    except ValueError:
        return None

    return candidate_abs


def _normalize_checkpoint_id(checkpoint_id: str) -> str | None:
    """规范化前端传入的 checkpoint id，禁止路径片段。"""
    raw = str(checkpoint_id or '').strip()
    if not raw or '/' in raw or '\\' in raw:
        return None
    if raw.endswith('.json'):
        raw = raw[:-5]
    if not raw.startswith('manifest_'):
        raw = f'manifest_{raw}'

    allowed = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-')
    if any(char not in allowed for char in raw):
        return None
    return raw


def _checkpoint_id_from_path(path: str | None) -> str:
    """从 manifest 路径提取稳定 checkpoint id。"""
    if not path:
        return ''
    return os.path.splitext(os.path.basename(path))[0]


def _state_version_id(version: str | None) -> str:
    """规范化 state version 名称，仅允许 before/after/current。"""
    raw = str(version or '').strip().lower()
    return raw if raw in {'before', 'after', 'current'} else ''


def _state_label_for_diff(checkpoint_id: str, version: str) -> str:
    return f"{checkpoint_id}/{version}"


def _load_json_file(path: str) -> dict:
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def _json_diff(left: dict, right: dict, left_label: str = 'left', right_label: str = 'right') -> str:
    """生成两个 JSON 状态之间的 unified diff。"""
    left_text = json.dumps(left or {}, ensure_ascii=False, indent=2, sort_keys=True)
    right_text = json.dumps(right or {}, ensure_ascii=False, indent=2, sort_keys=True)
    return ''.join(difflib.unified_diff(
        left_text.splitlines(keepends=True),
        right_text.splitlines(keepends=True),
        fromfile=left_label,
        tofile=right_label,
    ))


def _diff_stats(diff_text: str) -> dict:
    additions = 0
    deletions = 0
    hunks = 0
    for line in diff_text.splitlines():
        if line.startswith('@@'):
            hunks += 1
        elif line.startswith('+') and not line.startswith('+++'):
            additions += 1
        elif line.startswith('-') and not line.startswith('---'):
            deletions += 1
    return {"additions": additions, "deletions": deletions, "hunks": hunks}


def _read_checkpoint_state(project_id: str, checkpoint_id: str, version: str) -> tuple[str, dict, dict, str] | tuple[None, None, None, None]:
    """读取 checkpoint 的 before/after 状态，或项目当前状态。"""
    normalized_version = _state_version_id(version)
    if not normalized_version:
        return None, None, None, None

    if normalized_version == 'current':
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return None, None, None, None
        return 'current', {"project_id": project_id, "chapter_id": "current", "merge_strategy": "current"}, project.get('narrative_state', {}) or {}, 'current'

    normalized_id, manifest, manifest_path = _load_checkpoint_manifest(project_id, checkpoint_id)
    if not normalized_id or not manifest:
        return normalized_id, manifest, None, manifest_path

    state_ref = manifest.get(normalized_version, '')
    state_path = _resolve_checkpoint_path(state_ref, _checkpoint_root(project_id))
    if not state_path or not os.path.exists(state_path):
        return normalized_id, manifest, None, state_path

    return normalized_id, manifest, _load_json_file(state_path), state_path


def _state_size_summary(state: dict) -> dict:
    """返回叙事状态规模摘要，供总览页快速判断状态变化。"""
    state = state or {}
    return {
        "character_states": len(state.get('character_states') or []),
        "relationships": len(state.get('relationships') or {}),
        "foreshadowing": len(state.get('foreshadowing') or []),
        "timeline": len(state.get('timeline') or []),
        "reader_known_facts": len(state.get('reader_known_facts') or []),
        "world_state_keys": len(state.get('world_state') or {}),
    }


def _resolve_chapter_title(chapter_id: str) -> str:
    if not chapter_id or str(chapter_id).endswith('_rollback'):
        chapter_id = str(chapter_id or '').removesuffix('_rollback')
    chapter = ChapterManager.get_chapter(chapter_id) if chapter_id else None
    return chapter.get('title') or chapter.get('summary') or '' if chapter else ''


def _is_manifest_for_chapter(manifest: dict, chapter_id: str) -> bool:
    """确认 manifest 属于当前章节或该章节生成的回滚 checkpoint。"""
    manifest_chapter_id = str(manifest.get('chapter_id') or '')
    return manifest_chapter_id == chapter_id or manifest_chapter_id.startswith(f'{chapter_id}_rollback')


def _load_checkpoint_manifest(project_id: str, checkpoint_id: str) -> tuple[str, dict, str] | tuple[None, None, None]:
    """按安全 checkpoint id 读取 manifest。"""
    normalized_id = _normalize_checkpoint_id(checkpoint_id)
    if not normalized_id:
        return None, None, None

    root = _checkpoint_root(project_id)
    manifest_path = _resolve_checkpoint_path(f'{normalized_id}.json', root)
    if not manifest_path or not os.path.exists(manifest_path):
        return normalized_id, None, manifest_path

    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)

    return normalized_id, manifest, manifest_path


def _checkpoint_summary(manifest: dict, manifest_path: str, chapter: dict | None = None) -> dict:
    """生成前端历史列表/总览页需要的 checkpoint 摘要。"""
    checkpoint_id = _checkpoint_id_from_path(manifest_path)
    current_id = ''
    if chapter:
        current_id = _checkpoint_id_from_path(
            (chapter.get('narrative_state_checkpoint') or {}).get('manifest')
        )
    manifest_chapter_id = manifest.get('chapter_id', '')
    summary = {
        "checkpoint_id": checkpoint_id,
        "manifest_file": os.path.basename(manifest_path),
        "chapter_id": manifest_chapter_id,
        "source_chapter_id": str(manifest_chapter_id).removesuffix('_rollback'),
        "chapter_title": _resolve_chapter_title(str(manifest_chapter_id)),
        "project_id": manifest.get('project_id'),
        "created_at": manifest.get('created_at', ''),
        "merge_strategy": manifest.get('merge_strategy', ''),
        "is_rollback": str(manifest_chapter_id).endswith('_rollback') or manifest.get('merge_strategy') == 'rollback',
        "is_current": bool(current_id and checkpoint_id == current_id),
        "files": {
            "before": manifest.get('before', ''),
            "update": manifest.get('update', ''),
            "after": manifest.get('after', ''),
            "diff": manifest.get('diff', ''),
        },
    }

    diff_path = _resolve_checkpoint_path(manifest.get('diff', ''), _checkpoint_root(manifest.get('project_id', '')))
    if diff_path and os.path.exists(diff_path):
        try:
            with open(diff_path, 'r', encoding='utf-8') as f:
                summary["diff_stats"] = _diff_stats(f.read())
        except Exception:
            summary["diff_stats"] = {"additions": 0, "deletions": 0, "hunks": 0}
    else:
        summary["diff_stats"] = {"additions": 0, "deletions": 0, "hunks": 0}

    after_path = _resolve_checkpoint_path(manifest.get('after', ''), _checkpoint_root(manifest.get('project_id', '')))
    if after_path and os.path.exists(after_path):
        try:
            summary["after_summary"] = _state_size_summary(_load_json_file(after_path))
        except Exception:
            summary["after_summary"] = _state_size_summary({})
    return summary




def _list_project_checkpoint_summaries(project_id: str, current_checkpoint_id: str = '') -> list[dict]:
    """扫描项目级 checkpoint manifest，返回倒序摘要。"""
    checkpoint_root = _checkpoint_root(project_id)
    checkpoint_history = []
    if not os.path.isdir(checkpoint_root):
        return checkpoint_history

    for entry in os.scandir(checkpoint_root):
        if not entry.is_file(follow_symlinks=False):
            continue
        if not entry.name.startswith('manifest_') or not entry.name.endswith('.json'):
            continue
        try:
            manifest = _load_json_file(entry.path)
        except Exception:
            continue
        if manifest.get('project_id') != project_id:
            continue
        summary = _checkpoint_summary(manifest, entry.path)
        summary['is_current'] = bool(current_checkpoint_id and summary['checkpoint_id'] == current_checkpoint_id)
        checkpoint_history.append(summary)

    checkpoint_history.sort(
        key=lambda item: (item.get('created_at', ''), item.get('checkpoint_id', '')),
        reverse=True,
    )
    return checkpoint_history


@novel_bp.route('/project', methods=['POST'])
def create_novel_project():
    """创建新的小说项目"""
    try:
        data = request.get_json() or {}

        project = NovelProjectManager.create_project(
            name=data.get('name', 'Unnamed Novel'),
            genre=data.get('genre', ''),
            core_hook=data.get('core_hook') or data.get('hook', ''),
            theme=data.get('theme', ''),
        )

        if data.get('simulation_requirement'):
            project['simulation_requirement'] = data['simulation_requirement']
            NovelProjectManager.save_project(project)

        if data.get('world'):
            project = NovelProjectManager.update_world(project['project_id'], data['world'])
        if data.get('characters'):
            project = NovelProjectManager.update_characters(project['project_id'], data['characters'])
        if data.get('outline'):
            project = NovelProjectManager.update_outline(project['project_id'], data['outline'])
        if data.get('style'):
            project = NovelProjectManager.update_style(project['project_id'], data['style'])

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
        project = NovelProjectManager.get_project(project_id)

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
def update_novel_project(project_id: str):
    """更新小说项目（世界观、角色、大纲、风格等）"""
    try:
        data = request.get_json() or {}
        project = NovelProjectManager.get_project(project_id)

        if not project:
            return jsonify({
                "success": False,
                "error": f"小说项目 {project_id} 不存在"
            }), 404

        if 'world' in data:
            project = NovelProjectManager.update_world(project_id, data['world'])
        if 'characters' in data:
            project = NovelProjectManager.update_characters(project_id, data['characters'])
        if 'outline' in data:
            project = NovelProjectManager.update_outline(project_id, data['outline'])
        if 'style' in data:
            project = NovelProjectManager.update_style(project_id, data['style'])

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


@novel_bp.route('/project/list', methods=['GET'])
def list_novel_projects():
    """列出所有小说项目"""
    try:
        limit = request.args.get('limit', 50, type=int)
        projects = NovelProjectManager.list_projects(limit=limit)

        return jsonify({
            "success": True,
            "data": projects,
            "count": len(projects)
        })

    except Exception as e:
        logger.error(f"列出小说项目失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@novel_bp.route('/project/<project_id>', methods=['DELETE'])
def delete_novel_project(project_id: str):
    """删除小说项目"""
    try:
        success = NovelProjectManager.delete_project(project_id)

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
def upload_novel_materials(project_id: str):
    """上传小说材料文件到项目"""
    try:
        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400

        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        uploaded_files = request.files.getlist('files')
        if not uploaded_files or all(not f.filename for f in uploaded_files):
            return jsonify({"success": False, "error": "请上传文件"}), 400

        document_texts = []
        all_text = ""

        for file in uploaded_files:
            if file and file.filename:
                ext = os.path.splitext(file.filename)[1].lower().lstrip('.')
                if ext not in Config.ALLOWED_EXTENSIONS:
                    continue

                file_info = NovelProjectManager.save_file_to_project(project_id, file, file.filename)
                project['files'].append({
                    "filename": file_info["original_filename"],
                    "size": file_info["size"]
                })

                text = FileParser.extract_text(file_info["path"])
                text = TextProcessor.preprocess_text(text)
                document_texts.append(text)
                all_text += f"\n\n=== {file_info['original_filename']} ===\n{text}"

        if not document_texts:
            return jsonify({"success": False, "error": "未找到可处理的有效文件，请上传 PDF / MD / TXT / MARKDOWN 材料"}), 400

        if document_texts:
            NovelProjectManager.save_extracted_text(project_id, all_text)
            project['total_text_length'] = len(all_text)
            NovelProjectManager.save_project(project)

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
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        extracted_text_path = os.path.join(
            NovelProjectManager._get_project_dir(project_id), 'extracted_text.txt'
        )
        if not os.path.exists(extracted_text_path):
            return jsonify({"success": False, "error": "请先上传小说材料"}), 400

        from ..models.task import TaskManager, TaskStatus
        task_manager = TaskManager()
        task_id = task_manager.create_task(
            task_type="novel_graph_build",
            metadata={"project_id": project_id}
        )

        current_locale = get_locale()

        def run_build():
            set_locale(current_locale)
            try:
                task_manager.update_task(task_id, status=TaskStatus.PROCESSING, progress=0,
                                         message="正在分析小说材料，生成本体定义...")

                with open(extracted_text_path, 'r', encoding='utf-8') as f:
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
                project['status'] = NovelProjectStatus.ONTOLOGY_GENERATED.value
                NovelProjectManager.save_project(project)

                task_manager.update_task(task_id, progress=40, message="正在创建本地知识图谱...")

                project['status'] = NovelProjectStatus.GRAPH_BUILDING.value
                project['graph_build_task_id'] = task_id
                NovelProjectManager.save_project(project)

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

                project['graph_id'] = graph_id
                project['graph_build_task_id'] = None
                project['status'] = NovelProjectStatus.GRAPH_COMPLETED.value
                NovelProjectManager.save_project(project)

                graph_data = builder.get_graph_data(graph_id)
                node_count = graph_data.get('node_count', 0) if isinstance(graph_data, dict) else 0
                edge_count_g = graph_data.get('edge_count', 0) if isinstance(graph_data, dict) else 0

                task_manager.complete_task(task_id, result={
                    "project_id": project_id,
                    "graph_id": graph_id,
                    "nodes": node_count,
                    "edges": edge_count_g,
                    "ontology": project['ontology']
                })

            except Exception as e:
                logger.error(f"小说图谱构建失败: {str(e)}")
                logger.error(traceback.format_exc())
                task_manager.fail_task(task_id, str(e))

                project_update = NovelProjectManager.get_project(project_id)
                if project_update:
                    project_update['graph_build_task_id'] = None
                    project_update['status'] = NovelProjectStatus.FAILED.value
                    NovelProjectManager.save_project(project_update)

        thread = threading.Thread(target=run_build, daemon=True)
        thread.start()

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


@novel_bp.route('/project/<project_id>/checkpoints', methods=['GET'])
def list_project_checkpoints(project_id: str):
    """项目级 checkpoint 总览。"""
    try:
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        current_checkpoint_id = request.args.get('current_checkpoint_id', '')
        checkpoints = _list_project_checkpoint_summaries(project_id, current_checkpoint_id)
        chapters = ChapterManager.list_chapters(project_id)
        rollback_count = sum(1 for item in checkpoints if item.get('is_rollback'))

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "project_name": project.get('name', ''),
                "narrative_state_summary": _state_size_summary(project.get('narrative_state', {})),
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
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        include_state = request.args.get('include_state', 'false').lower() == 'true'
        normalized_id, manifest, manifest_path = _load_checkpoint_manifest(project_id, checkpoint_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "checkpoint 不属于该项目"}), 404

        data = {
            "project_id": project_id,
            "checkpoint_id": normalized_id,
            "checkpoint": _checkpoint_summary(manifest, manifest_path),
            "manifest": manifest,
        }
        if include_state:
            states = {}
            for version in ('before', 'update', 'after'):
                state_path = _resolve_checkpoint_path(manifest.get(version, ''), _checkpoint_root(project_id))
                if state_path and os.path.exists(state_path):
                    states[version] = _load_json_file(state_path)
            data['states'] = states

        return jsonify({"success": True, "data": data})

    except Exception as e:
        logger.error(f"读取项目 checkpoint 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/<checkpoint_id>/diff', methods=['GET'])
def get_project_checkpoint_diff(project_id: str, checkpoint_id: str):
    """读取项目历史 checkpoint diff。"""
    try:
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        normalized_id, manifest, manifest_path = _load_checkpoint_manifest(project_id, checkpoint_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if manifest.get('project_id') != project_id:
            return jsonify({"success": False, "error": "checkpoint 不属于该项目"}), 404

        diff_path = _resolve_checkpoint_path(manifest.get('diff', ''), _checkpoint_root(project_id))
        if not diff_path:
            return jsonify({"success": False, "error": "非法 diff 路径"}), 400
        if not os.path.exists(diff_path):
            return jsonify({"success": False, "error": "diff 文件不存在"}), 404

        with open(diff_path, 'r', encoding='utf-8') as f:
            diff_content = f.read()

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "checkpoint_id": normalized_id,
                "diff": diff_content,
                "diff_stats": _diff_stats(diff_content),
                "manifest": manifest,
                "checkpoint": _checkpoint_summary(manifest, manifest_path),
            }
        })

    except Exception as e:
        logger.error(f"读取项目 checkpoint diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/compare', methods=['GET', 'POST'])
def compare_project_checkpoint_state(project_id: str):
    """当前状态 vs 任意历史状态，或两个历史状态之间的可视化 diff 数据。"""
    try:
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        data = request.get_json(silent=True) or {}
        checkpoint_alias = data.get('checkpoint_id') or request.args.get('checkpoint_id') or ''
        left_checkpoint = data.get('left_checkpoint') or request.args.get('left_checkpoint') or ''
        left_version = data.get('left_version') or request.args.get('left_version') or 'current'
        right_checkpoint = data.get('right_checkpoint') or request.args.get('right_checkpoint') or checkpoint_alias or ''
        right_version = data.get('right_version') or request.args.get('right_version') or 'after'

        # 常用场景：不传 left 时，用当前状态对比右侧历史状态。
        left_checkpoint_id, left_manifest, left_state, left_path = _read_checkpoint_state(project_id, left_checkpoint, left_version)
        if left_state is None:
            return jsonify({"success": False, "error": "左侧状态不存在或参数非法"}), 404

        if not right_checkpoint and right_version != 'current':
            return jsonify({"success": False, "error": "缺少右侧 checkpoint id"}), 400
        right_checkpoint_id, right_manifest, right_state, right_path = _read_checkpoint_state(project_id, right_checkpoint, right_version)
        if right_state is None:
            return jsonify({"success": False, "error": "右侧状态不存在或参数非法"}), 404

        left_label = _state_label_for_diff(left_checkpoint_id or 'current', left_version)
        right_label = _state_label_for_diff(right_checkpoint_id or 'current', right_version)
        diff_content = _json_diff(left_state, right_state, left_label, right_label)

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "left": {
                    "checkpoint_id": left_checkpoint_id,
                    "version": left_version,
                    "path": left_path,
                    "summary": _state_size_summary(left_state),
                    "manifest": left_manifest,
                },
                "right": {
                    "checkpoint_id": right_checkpoint_id,
                    "version": right_version,
                    "path": right_path,
                    "summary": _state_size_summary(right_state),
                    "manifest": right_manifest,
                },
                "diff": diff_content,
                "diff_stats": _diff_stats(diff_content),
            }
        })

    except Exception as e:
        logger.error(f"对比 checkpoint 状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/checkpoint/<checkpoint_id>/rollback', methods=['POST'])
def rollback_project_checkpoint(project_id: str, checkpoint_id: str):
    """回滚项目叙事状态到任意历史 checkpoint 的 before/after 状态。"""
    try:
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        data = request.get_json(silent=True) or {}
        target_version = data.get('target_version') or data.get('version') or 'before'
        normalized_version = _state_version_id(target_version)
        if normalized_version not in {'before', 'after'}:
            return jsonify({"success": False, "error": "target_version 只能是 before 或 after"}), 400

        normalized_id, manifest, target_state, target_path = _read_checkpoint_state(project_id, checkpoint_id, normalized_version)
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
        rollback_checkpoint = NovelProjectManager.save_narrative_state_checkpoint(
            project_id=project_id,
            chapter_id=f"{source_chapter_id}_rollback",
            before_state=current_state,
            update_state=rollback_update,
            after_state=target_state,
            merge_strategy="rollback",
        )

        project = NovelProjectManager.update_narrative_state(project_id, target_state)

        # 若源章节存在，补充章节元数据，Review 页仍能展示本次回滚。
        source_chapter = ChapterManager.get_chapter(source_chapter_id.removesuffix('_rollback'))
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
            ChapterManager.save_chapter(source_chapter)
            try:
                ChapterManager.save_structured_chapter_markdown(source_chapter['chapter_id'], source_chapter)
            except Exception:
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




def _chapter_state_snapshot(chapter: dict) -> dict:
    """提取章节最终可用于连续性分析的叙事状态。"""
    if not chapter:
        return {}
    return chapter.get('confirmed_narrative_state') or chapter.get('narrative_state_update') or {}


def _chapter_state_summary(chapter: dict) -> dict:
    return _state_size_summary(_chapter_state_snapshot(chapter))


def _normalize_timeline_events(value) -> list:
    """把章节/写回里的 timeline 统一成事件列表。"""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                return [parsed]
        except Exception:
            return [line.strip() for line in value.split('\n') if line.strip()]
    if isinstance(value, dict):
        return [value]
    return []


def _latest_completed_chapter(project_id: str) -> dict | None:
    """获取最近一章，用于下一章推荐卡。"""
    chapters = [
        chapter for chapter in ChapterManager.list_chapters(project_id)
        if chapter.get('status') == ChapterStatus.COMPLETED.value
    ]
    if not chapters:
        return None
    chapters.sort(key=lambda item: (item.get('chapter_number') or 0, item.get('updated_at', '')))
    return chapters[-1]


def _build_next_chapter_recommendation(project: dict) -> dict:
    """生成下一章推荐卡：优先 LLM 创造性推荐，失败时规则兜底。"""
    project_id = project.get('project_id', '')
    next_number = _next_chapter_number(project_id)
    latest = _latest_completed_chapter(project_id)
    narrative_state = project.get('narrative_state', {}) or {}
    pending_foreshadowing = [
        item for item in narrative_state.get('foreshadowing', []) or []
        if isinstance(item, dict) and item.get('status') not in {'paid_off', 'abandoned'}
    ][:5]
    character_states = narrative_state.get('character_states', []) or []
    active_characters = [
        item.get('name') for item in character_states
        if isinstance(item, dict) and item.get('name')
    ][:5]

    hook = latest.get('next_chapter_hook', '') if latest else ''
    summary = latest.get('summary', '') if latest else ''
    recommendation = {
        "project_id": project_id,
        "chapter_number": next_number,
        "based_on_chapter": latest.get('chapter_id') if latest else None,
        "based_on_chapter_number": latest.get('chapter_number') if latest else None,
        "title_hint": f"第{next_number}章",
        "chapter_goal": [],
        "required_events": [],
        "appearing_characters": active_characters,
        "location": "",
        "emotional_target": "",
        "conflict_type": "",
        "secrets_to_reveal": [],
        "secrets_to_hide": [],
        "foreshadowing_to_add": [],
        "foreshadowing_to_payoff": [],
        "ending_hook": "",
        "reason": "",
    }

    if latest:
        recommendation["chapter_goal"].append(
            f"承接第{latest.get('chapter_number')}章：{summary[:80] or hook or '继续推进上一章事件'}"
        )
        if hook:
            recommendation["required_events"].append(f"回应上一章钩子：{hook}")
            recommendation["ending_hook"] = f"在解决「{hook[:40]}」后留下新的选择或危机"
        recommendation["reason"] = "基于最近章节摘要、下一章钩子、未回收伏笔和当前角色状态自动生成。"
    else:
        recommendation["chapter_goal"].append("建立开篇冲突、主角目标和读者钩子")
        recommendation["required_events"].append(project.get('core_hook') or "呈现核心卖点")
        recommendation["reason"] = "当前还没有已完成章节，因此推荐先完成开篇建构。"

    if pending_foreshadowing:
        recommendation["foreshadowing_to_payoff"] = [
            item.get('id') or item.get('content') or item.get('description')
            for item in pending_foreshadowing
            if item.get('id') or item.get('content') or item.get('description')
        ][:3]

    if not recommendation["appearing_characters"]:
        recommendation["appearing_characters"] = [
            item.get('name') for item in (project.get('characters') or [])[:4] if isinstance(item, dict) and item.get('name')
        ]

    try:
        llm = LLMClient(
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            model=Config.LLM_MODEL_NAME,
        )
        prompt = f"""你是小说下一章推荐 Agent。
请根据项目当前状态，生成更具创造性的下一章推荐卡。重点不是机械延续，而是提供一个“既合理又有新鲜感”的章节推进方案。

## 小说项目
{json.dumps({
    "name": project.get('name', ''),
    "genre": project.get('genre', ''),
    "core_hook": project.get('core_hook', ''),
    "theme": project.get('theme', ''),
    "audience": project.get('audience', ''),
    "style": project.get('style', {}),
    "author_preferences": project.get('author_preferences', {}),
}, ensure_ascii=False, indent=2)}

## 最近章节
{json.dumps(latest or {}, ensure_ascii=False, indent=2)}

## 当前叙事状态
{json.dumps(narrative_state, ensure_ascii=False, indent=2)}

## 当前规则推荐基线
{json.dumps(recommendation, ensure_ascii=False, indent=2)}

请输出 JSON，字段与下列一致：
```json
{{
  "project_id": "{project_id}",
  "chapter_number": {next_number},
  "based_on_chapter": "上一章 chapter_id",
  "based_on_chapter_number": 2,
  "title_hint": "章节标题或标题风格提示",
  "chapter_goal": ["目标1", "目标2"],
  "required_events": ["必须发生的事件"],
  "appearing_characters": ["角色A", "角色B"],
  "location": "主要地点",
  "emotional_target": "情绪目标",
  "conflict_type": "冲突类型",
  "secrets_to_reveal": ["可揭示内容"],
  "secrets_to_hide": ["需隐藏内容"],
  "foreshadowing_to_add": ["新伏笔"],
  "foreshadowing_to_payoff": ["要回收的伏笔"],
  "ending_hook": "章末钩子",
  "reason": "为什么这样推荐",
  "creative_angle": "创造性角度说明"
}}
```"""
        llm_result = llm.chat_json([
            {"role": "system", "content": "你是小说策划编辑，只输出 JSON。强调创造性、连续性与章末钩子。"},
            {"role": "user", "content": prompt},
        ])
        if isinstance(llm_result, dict):
            merged = dict(recommendation)
            for key in (
                "title_hint", "chapter_goal", "required_events", "appearing_characters",
                "location", "emotional_target", "conflict_type", "secrets_to_reveal",
                "secrets_to_hide", "foreshadowing_to_add", "foreshadowing_to_payoff",
                "ending_hook", "reason",
            ):
                value = llm_result.get(key)
                if value:
                    merged[key] = value
            merged["creative_angle"] = llm_result.get("creative_angle", "")
            merged["recommendation_source"] = "llm"
            merged["reason"] = merged.get("reason") or "LLM based recommendation"
            return merged
    except Exception as e:
        logger.warning(f"下一章推荐 LLM 失败，回退规则推荐: {e}")

    recommendation["recommendation_source"] = "rules_fallback"
    return recommendation


def _next_chapter_number(project_id: str) -> int:
    """返回继续生成时应使用的下一章编号。"""
    chapters = ChapterManager.list_chapters(project_id)
    existing_numbers = []
    for chapter in chapters:
        try:
            existing_numbers.append(int(chapter.get('chapter_number') or 0))
        except (TypeError, ValueError):
            continue
    return (max(existing_numbers) if existing_numbers else 0) + 1


def _normalize_generation_chapter_number(
    project_id: str,
    requested_number: int | str | None,
    allow_existing_chapter_number: bool = False,
) -> int:
    """
    规范化章节生成编号。

    默认生成入口用于“继续写下一章”，所以当前端误传已有章节号时，后端
    自动推进到 max(existing)+1，避免反复生成第一章。若以后要显式重写
    某章，可传 allow_existing_chapter_number=true。
    """
    next_number = _next_chapter_number(project_id)
    if requested_number is None or requested_number == '':
        return next_number

    try:
        chapter_number = int(requested_number)
    except (TypeError, ValueError):
        return next_number

    if chapter_number < 1:
        return next_number
    if not allow_existing_chapter_number and chapter_number < next_number:
        return next_number
    return chapter_number


def _chapter_batch_issues(chapters: list[dict]) -> dict:
    """对连续章节做轻量一致性校验，适合批量生成后的快速验收。"""
    ordered = sorted(chapters or [], key=lambda item: (item.get('chapter_number', 0), item.get('chapter_id', '')))
    reports: list[dict] = []
    issues: list[dict] = []
    seen_numbers: set[int] = set()
    seen_titles: dict[str, str] = {}
    previous_summary = None
    previous_number = None
    previous_state = None
    total_penalty = 0
    pending_writebacks = 0

    def add_issue(level: str, code: str, message: str, chapter_id: str = '', chapter_number: int | None = None):
        nonlocal total_penalty
        penalty = {'low': 5, 'medium': 10, 'high': 20}.get(level, 5)
        total_penalty += penalty
        issues.append({
            'level': level,
            'code': code,
            'message': message,
            'chapter_id': chapter_id,
            'chapter_number': chapter_number,
        })

    for chapter in ordered:
        chapter_id = chapter.get('chapter_id', '')
        chapter_number = chapter.get('chapter_number', 0) or 0
        title = str(chapter.get('title') or '').strip()
        summary = str(chapter.get('summary') or '').strip()
        draft_text = str(chapter.get('draft_text') or '').strip()
        state = _chapter_state_snapshot(chapter)
        state_summary = _chapter_state_summary(chapter)
        chapter_issues = []

        if chapter_number in seen_numbers:
            msg = f'章节号重复: {chapter_number}'
            add_issue('high', 'duplicate_chapter_number', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)
        seen_numbers.add(chapter_number)

        if previous_number is not None and chapter_number != previous_number + 1:
            msg = f'章节顺序不连续: {previous_number} -> {chapter_number}'
            add_issue('high', 'chapter_gap', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if title:
            if title in seen_titles and seen_titles[title] != chapter_id:
                msg = f'章节标题重复: {title}'
                add_issue('medium', 'duplicate_title', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)
            seen_titles[title] = chapter_id
        else:
            msg = '缺少章节标题'
            add_issue('medium', 'missing_title', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if not summary:
            msg = '缺少章节摘要'
            add_issue('medium', 'missing_summary', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if not draft_text:
            msg = '缺少正文草案'
            add_issue('high', 'missing_draft_text', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)

        if chapter.get('narrative_state_update') and not chapter.get('narrative_state_confirmed'):
            msg = '存在未确认的叙事状态写回'
            add_issue('medium', 'pending_writeback', msg, chapter_id, chapter_number)
            chapter_issues.append(msg)
            pending_writebacks += 1

        word_count = int(chapter.get('word_count') or 0)
        if word_count and draft_text:
            draft_len = len(draft_text)
            if draft_len < max(200, int(word_count * 0.55)):
                msg = f'正文长度明显低于目标字数: {draft_len}/{word_count}'
                add_issue('medium', 'word_count_drift', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)

        if previous_summary:
            if state_summary.get('timeline', 0) < max(0, previous_summary.get('timeline', 0) - 1):
                msg = '时间线规模突然收缩，可能存在回退或丢失'
                add_issue('low', 'timeline_regression', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)
            if state_summary.get('character_states', 0) == 0 and previous_summary.get('character_states', 0) > 0:
                msg = '角色状态在连续章节中被清空'
                add_issue('medium', 'character_state_reset', msg, chapter_id, chapter_number)
                chapter_issues.append(msg)
            if state_summary.get('foreshadowing', 0) > 0 and previous_summary.get('foreshadowing', 0) > 0:
                prev_fs = previous_state.get('foreshadowing', []) if isinstance(previous_state, dict) else []
                cur_fs = state.get('foreshadowing', []) if isinstance(state, dict) else []
                prev_ids = {str(item.get('id') or item.get('content') or '') for item in prev_fs if isinstance(item, dict)}
                cur_ids = {str(item.get('id') or item.get('content') or '') for item in cur_fs if isinstance(item, dict)}
                stuck = sorted(prev_ids & cur_ids)
                if stuck:
                    msg = f'伏笔持续未推进: {"、".join(stuck[:3])}'
                    add_issue('low', 'foreshadowing_stuck', msg, chapter_id, chapter_number)
                    chapter_issues.append(msg)

        reports.append({
            'chapter_id': chapter_id,
            'chapter_number': chapter_number,
            'title': title,
            'status': chapter.get('status', ''),
            'word_count': word_count,
            'scenes_count': len(chapter.get('scenes') or []),
            'state_summary': state_summary,
            'narrative_state_confirmed': bool(chapter.get('narrative_state_confirmed')),
            'issues': chapter_issues,
        })

        previous_summary = state_summary
        previous_number = chapter_number
        previous_state = state

    if len(ordered) > 1 and pending_writebacks:
        add_issue('medium', 'batch_pending_writebacks', f'批量章节中有 {pending_writebacks} 个待确认写回状态', ordered[-1].get('chapter_id', ''), ordered[-1].get('chapter_number', 0))

    continuity_score = max(0, 100 - total_penalty)
    status = 'pass' if not issues else ('warning' if continuity_score >= 70 else 'fail')
    return {
        'chapters': reports,
        'issues': issues,
        'continuity_score': continuity_score,
        'status': status,
        'summary': {
            'total_chapters': len(reports),
            'issue_count': len(issues),
            'pending_writebacks': pending_writebacks,
        }
    }


@novel_bp.route('/project/<project_id>/narrative-state', methods=['GET'])
def get_narrative_state(project_id: str):
    """获取叙事状态（角色状态、关系、伏笔、时间线）"""
    try:
        project = NovelProjectManager.get_project(project_id)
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
def update_narrative_state(project_id: str):
    """更新叙事状态（章节生成后写回）"""
    try:
        data = request.get_json() or {}

        project = NovelProjectManager.update_narrative_state(project_id, data)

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
        project = NovelProjectManager.get_project(project_id)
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
def update_author_preferences(project_id: str):
    """手动更新作者长期偏好。"""
    try:
        data = request.get_json() or {}
        project = NovelProjectManager.update_author_preferences(project_id, data)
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
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        events = NovelProjectManager.get_timeline_database(project_id)
        if not events:
            events = _normalize_timeline_events((project.get('narrative_state') or {}).get('timeline', []))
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
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404
        return jsonify({
            "success": True,
            "data": _build_next_chapter_recommendation(project)
        })
    except Exception as e:
        logger.error(f"生成下一章推荐失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/project/<project_id>/chapters/consistency-check', methods=['GET', 'POST'])
def check_project_chapter_consistency(project_id: str):
    """多章连续生成后的批量一致性校验。"""
    try:
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        data = request.get_json(silent=True) or {}
        chapter_ids = data.get('chapter_ids') or request.args.get('chapter_ids', '')
        if isinstance(chapter_ids, str):
            chapter_ids = [item.strip() for item in chapter_ids.split(',') if item.strip()]

        if chapter_ids:
            chapters = [ChapterManager.get_chapter(chapter_id) for chapter_id in chapter_ids]
            chapters = [chapter for chapter in chapters if chapter and chapter.get('project_id') == project_id]
        else:
            chapters = ChapterManager.list_chapters(project_id)

        result = _chapter_batch_issues(chapters)
        result['project_id'] = project_id
        result['project_name'] = project.get('name', '')
        return jsonify({"success": True, "data": result})

    except Exception as e:
        logger.error(f"章节批量一致性校验失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500




@novel_bp.route('/project/<project_id>/characters/generate', methods=['POST'])
def generate_characters(project_id: str):
    """从图谱生成角色卡"""
    try:
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        graph_id = project.get('graph_id')
        if not graph_id:
            return jsonify({"success": False, "error": "请先构建知识图谱"}), 400

        data = request.get_json() or {}

        task_manager = TaskManager()
        task_id = task_manager.create_task(
            task_type="character_generation",
            metadata={"project_id": project_id, "graph_id": graph_id}
        )

        project['character_generation_task_id'] = task_id
        NovelProjectManager.save_project(project)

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

                from ..services.zep_entity_reader import ZepEntityReader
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

                from ..services.novel_character_generator import NovelCharacterGenerator
                generator = NovelCharacterGenerator(graph_id=graph_id)
                characters = generator.generate_from_entities(
                    entities=entities,
                    style_config=project.get('style', {}),
                    novel_context=project.get('world', {}).get('background', '')
                )

                project_update = NovelProjectManager.update_characters(project_id, characters)
                NovelProjectManager.save_project({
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

                project_update = NovelProjectManager.get_project(project_id)
                if project_update:
                    project_update['character_generation_task_id'] = None
                    project_update['status'] = NovelProjectStatus.FAILED.value
                    NovelProjectManager.save_project(project_update)

        thread = threading.Thread(target=run_generate, daemon=True)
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
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        characters = project.get('characters', [])

        data = request.get_json() or {}
        chapter_number = data.get('chapter_number', 1)

        task_manager = TaskManager()
        task_id = task_manager.create_task(
            task_type="narrative_config_generation",
            metadata={"project_id": project_id}
        )

        project['narrative_config_task_id'] = task_id
        NovelProjectManager.save_project(project)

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

                from ..services.narrative_config_generator import NarrativeConfigGenerator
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
                NovelProjectManager.save_project(project)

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

                project_update = NovelProjectManager.get_project(project_id)
                if project_update:
                    project_update['narrative_config_task_id'] = None
                    project_update['status'] = NovelProjectStatus.FAILED.value
                    NovelProjectManager.save_project(project_update)

        thread = threading.Thread(target=run_generate, daemon=True)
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
        project = NovelProjectManager.get_project(project_id)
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


@novel_bp.route('/chapter/generate', methods=['POST'])
def generate_chapter():
    """生成章节（异步任务）"""
    chapter = None
    try:
        data = request.get_json() or {}

        project_id = data.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400

        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        if not project.get('narrative_config'):
            return jsonify({"success": False, "error": "请先生成叙事配置"}), 400

        graph_id = project.get('graph_id')
        chapter_number = _normalize_generation_chapter_number(
            project_id=project_id,
            requested_number=data.get('chapter_number'),
            allow_existing_chapter_number=bool(data.get('allow_existing_chapter_number')),
        )
        raw_chapter_request = data.get('chapter_request') or {}
        chapter_request = {
            **raw_chapter_request,
            "chapter_number": chapter_number,
        }

        chapter = ChapterManager.create_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_request=chapter_request
        )

        chapter_id = chapter['chapter_id']

        NovelProjectManager.save_project({
            **project,
            'status': NovelProjectStatus.CHAPTER_GENERATING.value
        })

        task_manager = TaskManager()
        task_id = task_manager.create_task(
            task_type="chapter_generation",
            metadata={
                "project_id": project_id,
                "chapter_id": chapter_id,
                "graph_id": graph_id,
            }
        )

        chapter['generation_task_id'] = task_id
        ChapterManager.save_chapter(chapter)

        from ..services.chapter_agent import ChiefEditorAgent

        current_locale = get_locale()

        def run_generation():
            set_locale(current_locale)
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
                chapter = ChapterManager.get_chapter(chapter_id)
                if chapter:
                    chapter['chapter_request'] = {
                        **chapter.get('chapter_request', {}),
                        'chapter_number': chapter_number,
                        'narrative_config': project.get('narrative_config', {}),
                        'chapter_plan': project.get('chapter_plan', {}),
                        'characters_config': project.get('characters_config', []),
                    }
                    ChapterManager.save_chapter(chapter)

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

                    current_chapter = ChapterManager.get_chapter(chapter_id)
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
                        ChapterManager.save_chapter(current_chapter)

                result = agent.generate_chapter(
                    chapter_id=chapter_id,
                    progress_callback=progress_callback,
                )

                if result.get('author_preference_learning'):
                    try:
                        NovelProjectManager.merge_author_preference_learning(
                            project_id=project_id,
                            learning=result.get('author_preference_learning') or {},
                            source_chapter_id=chapter_id,
                        )
                    except Exception as pref_error:
                        logger.warning(f"作者偏好学习写入失败，已跳过: {pref_error}")

                ChapterManager.save_chapter(result)
                ChapterManager.save_structured_chapter_markdown(chapter_id, result)

                project_update = NovelProjectManager.get_project(project_id)
                if project_update:
                    chapters = project_update.get('chapters', [])
                    if chapter_id not in chapters:
                        chapters.append(chapter_id)
                    project_update['chapters'] = chapters
                    project_update['status'] = NovelProjectStatus.READY.value
                    NovelProjectManager.save_project(project_update)

                final_chapter = ChapterManager.get_chapter(chapter_id)
                if final_chapter:
                    final_chapter['status'] = ChapterStatus.COMPLETED.value
                    final_chapter['progress'] = 100
                    final_chapter['progress_message'] = '章节生成完成'
                    final_chapter['generation_task_id'] = None
                    ChapterManager.save_chapter(final_chapter)
                    ChapterManager.save_structured_chapter_markdown(chapter_id, final_chapter)

                task_manager.complete_task(
                    task_id,
                    result={
                        "chapter_id": chapter_id,
                        "project_id": project_id,
                        "status": "completed"
                    }
                )

            except Exception as e:
                logger.error(f"章节生成失败: {str(e)}")
                logger.error(traceback.format_exc())
                task_manager.fail_task(task_id, str(e))

                if chapter is not None:
                    ChapterManager.save_chapter({
                        **chapter,
                        'status': ChapterStatus.FAILED.value,
                        'generation_task_id': None,
                        'error': str(e)
                    })

                project_update = NovelProjectManager.get_project(project_id)
                if project_update:
                    project_update['status'] = NovelProjectStatus.READY.value
                    NovelProjectManager.save_project(project_update)

        thread = threading.Thread(target=run_generation, daemon=True)
        thread.start()

        return jsonify({
            "success": True,
            "data": {
                "project_id": project_id,
                "chapter_id": chapter_id,
                "chapter_number": chapter_number,
                "task_id": task_id,
                "status": "generating",
                "message": "章节生成任务已启动"
            }
        })

    except Exception as e:
        logger.error(f"启动章节生成失败: {str(e)}")
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }), 500


@novel_bp.route('/chapter/<chapter_id>', methods=['GET'])
def get_chapter(chapter_id: str):
    """获取章节详情"""
    try:
        chapter = ChapterManager.get_chapter(chapter_id)

        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        return jsonify({
            "success": True,
            "data": chapter
        })

    except Exception as e:
        logger.error(f"获取章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>', methods=['PUT'])
def update_chapter(chapter_id: str):
    """更新章节内容（作者修改后保存）"""
    try:
        data = request.get_json() or {}

        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        should_snapshot = any(key in data for key in ('draft_text', 'title', 'summary'))
        if should_snapshot:
            ChapterManager.save_chapter_version(chapter_id, reason=data.get('version_reason') or 'before manual edit')

        if 'draft_text' in data:
            chapter['draft_text'] = data['draft_text']
        if 'title' in data:
            chapter['title'] = data['title']
        if 'summary' in data:
            chapter['summary'] = data['summary']
        if 'scenes' in data:
            chapter['scenes'] = data['scenes']
        if 'narrative_state_update' in data:
            chapter['narrative_state_update'] = data['narrative_state_update']

        ChapterManager.save_chapter(chapter)

        if 'draft_text' in data:
            ChapterManager.save_full_chapter_markdown(chapter_id, chapter['draft_text'])

        return jsonify({
            "success": True,
            "data": chapter
        })

    except Exception as e:
        logger.error(f"更新章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>', methods=['DELETE'])
def delete_chapter(chapter_id: str):
    """删除章节，并从所属小说项目的章节索引中移除。"""
    try:
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        if chapter.get('generation_task_id'):
            return jsonify({
                "success": False,
                "error": "章节仍在生成中，请等待任务结束后再删除"
            }), 409

        project_id = chapter.get('project_id')
        project = NovelProjectManager.get_project(project_id) if project_id else None
        if not project:
            return jsonify({"success": False, "error": "章节所属项目不存在"}), 404

        success = ChapterManager.delete_chapter(chapter_id)
        if not success:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_chapters = project.get('chapters') or []
        if chapter_id in project_chapters:
            project['chapters'] = [cid for cid in project_chapters if cid != chapter_id]
            NovelProjectManager.save_project(project)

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
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        versions = ChapterManager.list_chapter_versions(chapter_id)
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
        diff = ChapterManager.diff_chapter_version(chapter_id, version_id)
        if diff is None:
            return jsonify({"success": False, "error": "章节版本不存在"}), 404
        return jsonify({"success": True, "data": {"diff": diff}})
    except Exception as e:
        logger.error(f"章节版本 diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/version/<version_id>/restore', methods=['POST'])
def restore_chapter_version(chapter_id: str, version_id: str):
    """将章节正文/标题/摘要回滚到指定版本。"""
    try:
        restored = ChapterManager.restore_chapter_version(chapter_id, version_id)
        if not restored:
            return jsonify({"success": False, "error": "章节版本不存在"}), 404
        return jsonify({"success": True, "data": restored})
    except Exception as e:
        logger.error(f"章节版本恢复失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/confirm-state', methods=['POST'])
def confirm_narrative_state(chapter_id: str):
    """确认并写回叙事状态更新（§14.3: 状态写回需人工确认）"""
    try:
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        state_update = chapter.get('narrative_state_update')
        if not state_update:
            return jsonify({"success": False, "error": "该章节没有叙事状态更新"}), 400

        data = request.get_json() or {}
        if data.get('narrative_state'):
            state_update = data.get('narrative_state')
        merge_strategy = data.get('merge_strategy', 'merge')

        project_id = chapter['project_id']
        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        current_state = project.get('narrative_state', {})

        if merge_strategy == 'replace':
            updated_state = state_update
        else:
            new_timeline = _normalize_timeline_events(state_update.get('timeline', []))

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
            merged_timeline = current_state.get('timeline', []) + new_timeline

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

        checkpoint_paths = NovelProjectManager.save_narrative_state_checkpoint(
            project_id=project_id,
            chapter_id=chapter_id,
            before_state=current_state,
            update_state=state_update,
            after_state=updated_state,
            merge_strategy=merge_strategy,
        )

        project = NovelProjectManager.update_narrative_state(project_id, updated_state)
        if project.get('narrative_state') != updated_state:
            project['narrative_state'] = updated_state
            NovelProjectManager.save_project(project)

        chapter['narrative_state_confirmed'] = True
        chapter['confirmed_narrative_state'] = updated_state
        chapter['narrative_state_update'] = state_update
        chapter['narrative_state_checkpoint'] = checkpoint_paths
        chapter['status'] = ChapterStatus.COMPLETED.value
        ChapterManager.save_chapter(chapter)
        ChapterManager.save_structured_chapter_markdown(chapter_id, chapter)

        try:
            NovelProjectManager.append_timeline_database(
                project_id=project_id,
                chapter=chapter,
                timeline_events=_normalize_timeline_events(state_update.get('timeline', [])),
            )
        except Exception as timeline_error:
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
        chapters = ChapterManager.list_chapters(project_id)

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
        logs = ChapterManager.get_agent_logs(chapter_id, from_line=from_line)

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
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_id = chapter.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "章节缺少项目ID"}), 400
        checkpoint_root = _checkpoint_root(project_id)
        current_checkpoint_id = _checkpoint_id_from_path(
            (chapter.get('narrative_state_checkpoint') or {}).get('manifest')
        )

        checkpoint_history = []
        if os.path.isdir(checkpoint_root):
            for entry in os.scandir(checkpoint_root):
                if not entry.is_file(follow_symlinks=False):
                    continue
                if not entry.name.startswith('manifest_') or not entry.name.endswith('.json'):
                    continue

                try:
                    with open(entry.path, 'r', encoding='utf-8') as f:
                        manifest = json.load(f)
                except Exception:
                    continue

                if not _is_manifest_for_chapter(manifest, chapter_id):
                    continue

                checkpoint_history.append(_checkpoint_summary(manifest, entry.path, chapter))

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
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        checkpoint = chapter.get('narrative_state_checkpoint') or {}
        diff_path = checkpoint.get('diff')
        if not diff_path:
            return jsonify({"success": False, "error": "该章节没有状态写回 diff"}), 404

        project_id = chapter.get('project_id')
        checkpoint_root = _checkpoint_root(project_id)
        diff_abs = _resolve_checkpoint_path(diff_path, checkpoint_root)
        if not diff_abs:
            return jsonify({"success": False, "error": "非法 diff 路径"}), 400
        if not os.path.exists(diff_abs):
            return jsonify({"success": False, "error": "diff 文件不存在"}), 404

        with open(diff_abs, 'r', encoding='utf-8') as f:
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
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_id = chapter.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "章节缺少项目ID"}), 400
        normalized_id, manifest, manifest_path = _load_checkpoint_manifest(project_id, checkpoint_id)
        if not normalized_id:
            return jsonify({"success": False, "error": "非法 checkpoint id"}), 400
        if not manifest_path or not manifest:
            return jsonify({"success": False, "error": "checkpoint 不存在"}), 404
        if not _is_manifest_for_chapter(manifest, chapter_id):
            return jsonify({"success": False, "error": "checkpoint 不属于该章节"}), 404

        checkpoint_root = _checkpoint_root(project_id)
        diff_path = _resolve_checkpoint_path(manifest.get('diff', ''), checkpoint_root)
        if not diff_path:
            return jsonify({"success": False, "error": "非法 diff 路径"}), 400
        if not os.path.exists(diff_path):
            return jsonify({"success": False, "error": "diff 文件不存在"}), 404

        with open(diff_path, 'r', encoding='utf-8') as f:
            diff_content = f.read()

        return jsonify({
            "success": True,
            "data": {
                "chapter_id": chapter_id,
                "project_id": project_id,
                "checkpoint_id": normalized_id,
                "diff": diff_content,
                "manifest": manifest,
                "checkpoint": _checkpoint_summary(manifest, manifest_path, chapter),
            }
        })

    except Exception as e:
        logger.error(f"读取历史 checkpoint diff 失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/rollback-state', methods=['POST'])
def rollback_narrative_state(chapter_id: str):
    """兼容章节页旧入口：默认回滚到当前章节 checkpoint 的 before 状态。"""
    try:
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter:
            return jsonify({"success": False, "error": f"章节 {chapter_id} 不存在"}), 404

        project_id = chapter.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "章节缺少项目ID"}), 400

        checkpoint = chapter.get('narrative_state_checkpoint') or {}
        checkpoint_id = _checkpoint_id_from_path(checkpoint.get('manifest'))
        if not checkpoint_id:
            return jsonify({"success": False, "error": "该章节没有可回滚的 checkpoint"}), 404

        data = request.get_json(silent=True) or {}
        data.setdefault('target_version', 'before')
        with current_app.test_request_context(json=data):
            return rollback_project_checkpoint(project_id, checkpoint_id)

    except Exception as e:
        logger.error(f"回滚叙事状态失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/<chapter_id>/download', methods=['GET'])
def download_chapter(chapter_id: str):
    """下载章节Markdown文件"""
    try:
        md_path = os.path.join(ChapterManager._get_chapter_dir(chapter_id), 'full_chapter.md')
        if not os.path.exists(md_path):
            chapter = ChapterManager.get_chapter(chapter_id)
            if chapter and chapter.get('draft_text'):
                ChapterManager.save_structured_chapter_markdown(chapter_id, chapter)
            else:
                return jsonify({"success": False, "error": "章节内容不存在"}), 404

        return send_file(
            md_path,
            as_attachment=True,
            download_name=f"chapter_{chapter_id}.md"
        )

    except Exception as e:
        logger.error(f"下载章节失败: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500


@novel_bp.route('/chapter/chat', methods=['POST'])
def chat_with_chapter_agent():
    """与总编Agent对话（深度交互）"""
    try:
        data = request.get_json() or {}

        project_id = data.get('project_id')
        chapter_id = data.get('chapter_id')
        message = data.get('message')
        chat_history = data.get('chat_history', [])
        agent_type = data.get('agent_type', 'chief_editor')

        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400
        if not message:
            return jsonify({"success": False, "error": "缺少消息内容"}), 400

        project = NovelProjectManager.get_project(project_id)
        if not project:
            return jsonify({"success": False, "error": f"小说项目 {project_id} 不存在"}), 404

        graph_id = project.get('graph_id')
        if not graph_id:
            return jsonify({"success": False, "error": "请先构建知识图谱"}), 400

        from ..services.chapter_agent import ChiefEditorAgent

        chapter_context = None
        if chapter_id:
            chapter = ChapterManager.get_chapter(chapter_id)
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
        data = request.get_json() or {}

        project_id = data.get('project_id')
        if not project_id:
            return jsonify({"success": False, "error": "缺少项目ID"}), 400

        project = NovelProjectManager.get_project(project_id)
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

                from ..services.chapter_agent import ChiefEditorAgent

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

        thread = threading.Thread(target=run_simulation, daemon=True)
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
