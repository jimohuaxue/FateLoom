"""小说引擎 API 数据契约骨架。

当前路由仍保持兼容的 dict 入参/出参；这些 Pydantic schema 用作：
- 新接口和重构接口的请求/响应契约
- API 文档生成的来源
- 后续从文件存储迁移到 Repository/Database 时的边界层
"""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError


T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """统一 API 响应壳。"""

    success: bool = True
    data: T | None = None
    error: str | None = None
    message: str | None = None


class ErrorResponse(BaseModel):
    success: Literal[False] = False
    error: str
    traceback: str | None = None


class NovelProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str = "Unnamed Novel"
    genre: str = ""
    core_hook: str = ""
    hook: str = ""
    theme: str = ""
    simulation_requirement: str | None = None
    world: dict[str, Any] | None = None
    characters: list[dict[str, Any]] | None = None
    outline: dict[str, Any] | None = None
    style: dict[str, Any] | None = None


class NovelProjectUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    world: dict[str, Any] | None = None
    characters: list[dict[str, Any]] | None = None
    character_review_reason: str | None = None
    outline: dict[str, Any] | None = None
    style: dict[str, Any] | None = None


class NarrativeStateUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    character_states: list[dict[str, Any]] = Field(default_factory=list)
    relationships: dict[str, Any] = Field(default_factory=dict)
    foreshadowing: list[dict[str, Any]] = Field(default_factory=list)
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    reader_known_facts: list[Any] = Field(default_factory=list)
    world_state: dict[str, Any] = Field(default_factory=dict)


class AuthorPreferencesUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")


class CheckpointCompareRequest(BaseModel):
    left_checkpoint: str = ""
    left_version: Literal["before", "after", "current"] = "current"
    right_checkpoint: str = ""
    right_version: Literal["before", "after", "current"] = "before"


class CheckpointRollbackRequest(BaseModel):
    target_version: Literal["before", "after"] = "before"
    reason: str = ""


class CharacterReviewRollbackRequest(BaseModel):
    target_version: Literal["before", "after"] = "before"
    reason: str = ""


class GenerateCharactersRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    force_regenerate: bool = False


class GenerateNarrativeConfigRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    force_regenerate: bool = False


class GenerateChapterRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    project_id: str
    chapter_number: int | None = None
    allow_existing_chapter_number: bool = False
    chapter_request: dict[str, Any] = Field(default_factory=dict)
    use_recommendation: bool = True


class RecoveryDraftRequest(BaseModel):
    title: str
    summary: str
    draft_text: str
    base_updated_at: str
    saved_at: str | None = None


class ChapterUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    base_updated_at: str | None = None
    draft_saved_at: str | None = None
    title: str | None = None
    summary: str | None = None
    draft_text: str | None = None
    scenes: list[dict[str, Any]] | None = None
    narrative_state_update: dict[str, Any] | None = None


class ConfirmNarrativeStateRequest(BaseModel):
    merge_strategy: Literal["merge", "replace"] = "merge"
    reason: str = ""


class ChapterRollbackStateRequest(BaseModel):
    target_version: Literal["before", "after"] = "before"
    checkpoint_id: str | None = None
    reason: str = ""


class ChapterChatRequest(BaseModel):
    project_id: str
    chapter_id: str
    message: str
    history: list[dict[str, Any]] = Field(default_factory=list)


class SimulateBranchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    project_id: str
    chapter_id: str | None = None
    prompt: str = ""
    branches: int = 3


def parse_json_payload(schema_cls: type[BaseModel], payload: dict[str, Any] | None) -> tuple[BaseModel | None, dict[str, Any] | None]:
    """把 Flask JSON payload 转成 Pydantic model。

    返回 `(model, None)` 表示成功；返回 `(None, error)` 表示校验失败。
    error 可直接放进统一错误响应。
    """

    try:
        return schema_cls.model_validate(payload or {}), None
    except ValidationError as exc:
        return None, {
            "success": False,
            "error": "请求参数校验失败",
            "details": exc.errors(),
        }


def model_to_payload(model: BaseModel) -> dict[str, Any]:
    """保留旧路由的 dict 处理习惯，同时利用 schema 完成类型规范化。"""

    return model.model_dump(exclude_none=True)
