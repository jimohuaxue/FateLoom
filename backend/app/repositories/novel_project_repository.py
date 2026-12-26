"""Novel project repository.

这是 API/service 与底层存储之间的边界。当前委托 NovelProjectManager；
下一阶段迁移 PostgreSQL 时，优先替换本类实现，而不是修改 API 路由。
"""

from __future__ import annotations

from typing import Any

from ..models.novel_project import NovelProjectManager


class NovelProjectRepository:
    """小说项目存储门面。"""

    def create(self, name: str = "Unnamed Novel", genre: str = "", core_hook: str = "", theme: str = "") -> dict[str, Any]:
        return NovelProjectManager.create_project(
            name=name,
            genre=genre,
            core_hook=core_hook,
            theme=theme,
        )

    def save(self, project: dict[str, Any]) -> None:
        NovelProjectManager.save_project(project)

    def get(self, project_id: str) -> dict[str, Any] | None:
        return NovelProjectManager.get_project(project_id)

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        return NovelProjectManager.list_projects(limit=limit)

    def search(self, query: str, offset: int, limit: int, *, library: bool = False) -> dict[str, Any]:
        return NovelProjectManager.search_projects(query, offset, limit, library=library)

    def delete(self, project_id: str) -> bool:
        return NovelProjectManager.delete_project(project_id)

    def update_world(self, project_id: str, world: dict[str, Any]) -> dict[str, Any]:
        return NovelProjectManager.update_world(project_id, world)

    def update_characters(self, project_id: str, characters: list[dict[str, Any]]) -> dict[str, Any]:
        return NovelProjectManager.update_characters(project_id, characters)

    def update_outline(self, project_id: str, outline: dict[str, Any]) -> dict[str, Any]:
        return NovelProjectManager.update_outline(project_id, outline)

    def update_style(self, project_id: str, style: dict[str, Any]) -> dict[str, Any]:
        return NovelProjectManager.update_style(project_id, style)

    def update_author_preferences(self, project_id: str, preferences: dict[str, Any]) -> dict[str, Any]:
        return NovelProjectManager.update_author_preferences(project_id, preferences)

    def merge_author_preference_learning(self, project_id: str, learning: dict[str, Any], source_chapter_id: str = "") -> dict[str, Any]:
        return NovelProjectManager.merge_author_preference_learning(
            project_id=project_id,
            learning=learning,
            source_chapter_id=source_chapter_id,
        )

    def update_narrative_state(self, project_id: str, state: dict[str, Any]) -> dict[str, Any]:
        return NovelProjectManager.update_narrative_state(project_id, state)

    def save_file_to_project(self, project_id: str, file_storage, original_filename: str) -> dict[str, str]:
        return NovelProjectManager.save_file_to_project(project_id, file_storage, original_filename)

    def save_extracted_text(self, project_id: str, text: str) -> None:
        NovelProjectManager.save_extracted_text(project_id, text)

    def get_extracted_text(self, project_id: str) -> str | None:
        return NovelProjectManager.get_extracted_text(project_id)

    def project_dir(self, project_id: str) -> str:
        return NovelProjectManager._get_project_dir(project_id)

    def state_dir(self, project_id: str) -> str:
        return NovelProjectManager._get_state_dir(project_id)
