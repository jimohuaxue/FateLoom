"""Chapter repository boundary."""

from __future__ import annotations

from typing import Any

from ..models.chapter import ChapterManager


class ChapterRepository:
    """章节存储门面。"""

    def create(self, project_id: str, chapter_number: int, chapter_request: dict[str, Any] | None = None) -> dict[str, Any]:
        return ChapterManager.create_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_request=chapter_request,
        )

    def save(self, chapter: dict[str, Any]) -> None:
        ChapterManager.save_chapter(chapter)

    def get(self, chapter_id: str) -> dict[str, Any] | None:
        return ChapterManager.get_chapter(chapter_id)

    def list_by_project(self, project_id: str) -> list[dict[str, Any]]:
        return ChapterManager.list_chapters(project_id)

    def delete(self, chapter_id: str) -> bool:
        return ChapterManager.delete_chapter(chapter_id)

    def save_version(self, chapter_id: str, reason: str = "manual save") -> dict[str, Any] | None:
        return ChapterManager.save_chapter_version(chapter_id, reason=reason)

    def list_versions(self, chapter_id: str) -> list[dict[str, Any]]:
        return ChapterManager.list_chapter_versions(chapter_id)

    def diff_version(self, chapter_id: str, version_id: str) -> str | None:
        return ChapterManager.diff_chapter_version(chapter_id, version_id)

    def restore_version(self, chapter_id: str, version_id: str) -> dict[str, Any] | None:
        return ChapterManager.restore_chapter_version(chapter_id, version_id)

    def get_agent_logs(self, chapter_id: str, from_line: int = 0) -> list[dict[str, Any]]:
        return ChapterManager.get_agent_logs(chapter_id, from_line=from_line)

    def save_structured_markdown(self, chapter_id: str, chapter: dict[str, Any] | None = None) -> None:
        ChapterManager.save_structured_chapter_markdown(chapter_id, chapter)

    def save_full_markdown(self, chapter_id: str, markdown: str) -> None:
        ChapterManager.save_full_chapter_markdown(chapter_id, markdown)

    def get_full_markdown(self, chapter_id: str) -> str | None:
        return ChapterManager.get_full_chapter_markdown(chapter_id)

    def chapter_dir(self, chapter_id: str) -> str:
        return ChapterManager._get_chapter_dir(chapter_id)
