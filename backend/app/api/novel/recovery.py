"""Repair interrupted novel preparation on access, not by rescanning every book."""
import os
from pathlib import Path

from ...models import (ChapterManager, ChapterStatus, NovelProjectManager, NovelProjectStatus,
                       TaskManager, TaskStatus)
from ...writing_store import locked as path_lock
from ...writing_store import atomic_write_json


STAGES = {
    'graph': ('graph_build_task_id', 'novel_graph_build'),
    'characters': ('character_generation_task_id', 'character_generation'),
    'config': ('narrative_config_task_id', 'narrative_config_generation'),
}


def _reason(task):
    if not task:
        return 'missing'
    if task.error == 'Task was interrupted by backend restart':
        return 'interrupted'
    return 'failed'


def reopen_project(project_id):
    path = NovelProjectManager._get_project_meta_path(project_id)
    with path_lock(path):
        project = NovelProjectManager.get_project(project_id)
        if not project or project.get('project_id') != project_id:
            return None
        changed = False
        for stage, (key, _) in STAGES.items():
            tid = project.get(key)
            if not tid:
                continue
            task = TaskManager().get_task(tid)
            if task and task.status in (TaskStatus.PROCESSING, TaskStatus.PENDING):
                continue
            project[key] = None
            changed = True
            if not task or task.status == TaskStatus.FAILED:
                project['task_failure'] = {'stage': stage, 'reason': _reason(task)}
                project['status'] = NovelProjectStatus.FAILED.value
        if changed:
            # Recovery itself must not reorder the author's library.
            atomic_write_json(path, project)
        return project


def reserve_stage(project_id, stage):
    """Reserve before starting a worker. Return the current task on duplicate clicks."""
    path = NovelProjectManager._get_project_meta_path(project_id)
    key, kind = STAGES[stage]
    with path_lock(path):
        project = reopen_project(project_id)
        if not project:
            raise ValueError('Project no longer exists')
        for other, (field, _) in STAGES.items():
            if project.get(field):
                return project, project[field], other
        metadata = {'project_id': project_id}
        if stage == 'characters':
            metadata['graph_id'] = project['graph_id']
        tid = TaskManager().create_task(kind, metadata)
        project[key] = tid
        project.pop('task_failure', None)
        project['status'] = {
            'graph': NovelProjectStatus.GRAPH_BUILDING.value,
            'characters': NovelProjectStatus.GRAPH_COMPLETED.value,
            'config': NovelProjectStatus.CHARACTERS_GENERATED.value,
        }[stage]
        try:
            NovelProjectManager.save_project(project)
        except Exception as exc:
            TaskManager().fail_task(tid, str(exc))
            raise
        return project, tid, None


def finish_stage(project_id, stage, task_id, updates):
    # A worker must not restore a deleted project, overwrite edits made since
    # launch or detach a newer worker when an old one fails late.
    key, _ = STAGES[stage]
    with path_lock(NovelProjectManager._get_project_meta_path(project_id)):
        current = NovelProjectManager.get_project(project_id)
        if not current or current.get(key) != task_id:
            return False
        current.update(updates)
        current[key] = None
        NovelProjectManager.save_project(current)
        return True


def complete_stage(project_id, stage, task_id, updates, result):
    """Only report success if this attempt published its result to the project."""
    if not finish_stage(project_id, stage, task_id, updates):
        TaskManager().fail_task(task_id, 'Result discarded: project deleted or task superseded')
        return
    TaskManager().complete_task(task_id, result=result)


def fail_stage(project_id, stage, task_id, error):
    try:
        finish_stage(project_id, stage, task_id, {
            'task_failure': {'stage': stage, 'reason': 'failed'},
            'status': NovelProjectStatus.FAILED.value,
        })
    finally:
        TaskManager().fail_task(task_id, str(error))


def start_stage(threading, worker, project_id, stage, task_id):
    try:
        threading.Thread(target=worker, daemon=True).start()
    except Exception as exc:
        fail_stage(project_id, stage, task_id, exc)
        raise


def chapter_path(chapter_id):
    return os.path.join(ChapterManager._get_chapter_dir(chapter_id), 'chapter.json')


def draft_path(chapter_id):
    return Path(ChapterManager._get_chapter_dir(chapter_id)) / 'recovery-draft.json'


def settle_book(project_id, chapter_id):
    """Reconcile the library index without modifying the author's edit time."""
    path = NovelProjectManager._get_project_meta_path(project_id)
    with path_lock(path):
        book = NovelProjectManager.get_project(project_id)
        if not book:
            return
        if chapter_id not in book.setdefault('chapters', []):
            book['chapters'].append(chapter_id)
        if book.get('status') == NovelProjectStatus.CHAPTER_GENERATING.value:
            if not any(c.get('generation_task_id') for c in ChapterManager.list_chapters(project_id)):
                book['status'] = NovelProjectStatus.READY.value
        atomic_write_json(path, book)


def reopen_chapter(chapter_id):
    path = chapter_path(chapter_id)
    with path_lock(path):
        chapter = ChapterManager.get_chapter(chapter_id)
        if not chapter or chapter.get('chapter_id') != chapter_id:
            return None
        tid = chapter.get('generation_task_id')
        if not tid:
            return chapter
        task = TaskManager().get_task(tid)
        if task and task.status in (TaskStatus.PENDING, TaskStatus.PROCESSING):
            return chapter
        chapter['generation_task_id'] = None
        if task and task.status == TaskStatus.COMPLETED:
            chapter['status'] = ChapterStatus.COMPLETED.value
        else:
            chapter.update(status=ChapterStatus.FAILED.value, progress=0,
                           progress_message='', generation_failure=_reason(task))
        atomic_write_json(path, chapter)
        settle_book(chapter['project_id'], chapter_id)
        return chapter