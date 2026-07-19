"""Checkpoint repository boundary."""

from __future__ import annotations

from typing import Any

from ..models.novel_project import NovelProjectManager


class CheckpointRepository:
    """叙事状态 checkpoint 存储门面。"""

    def save_narrative_state_checkpoint(
        self,
        project_id: str,
        chapter_id: str,
        before_state: dict[str, Any],
        update_state: dict[str, Any],
        after_state: dict[str, Any],
        merge_strategy: str = "merge",
    ) -> dict[str, str]:
        return NovelProjectManager.save_narrative_state_checkpoint(
            project_id=project_id,
            chapter_id=chapter_id,
            before_state=before_state,
            update_state=update_state,
            after_state=after_state,
            merge_strategy=merge_strategy,
        )
