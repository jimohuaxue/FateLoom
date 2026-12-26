# Narrative State Schema

叙事状态是 MiroNovel 的世界线核心。每次章节确认写回前后都会生成 checkpoint，便于 diff、审阅与 rollback。

## 顶层结构

```json
{
  "character_states": [],
  "relationships": {},
  "foreshadowing": [],
  "timeline": [],
  "reader_known_facts": [],
  "world_state": {}
}
```

## 字段说明

| 字段 | 类型 | 作用 |
|---|---|---|
| `character_states` | array<object> | 每个角色的当前目标、情绪、秘密、弧光阶段等 |
| `relationships` | object | 角色之间的关系矩阵 |
| `foreshadowing` | array<object> | 伏笔种植、强化、回收、废弃状态 |
| `timeline` | array<object> | 长篇时间线事件；确认章节后也会写入 PostgreSQL timeline store |
| `reader_known_facts` | array | 读者已经知道的信息，用于防止错误悬念 |
| `world_state` | object | 世界规则、势力、地点、物件、宏观局势变化 |

## character_states 建议结构

```json
{
  "name": "角色名",
  "current_goal": "当前目标",
  "current_emotion": "当前情绪",
  "known_secrets": [],
  "hidden_motivation": "隐藏动机",
  "relationship_changes": {},
  "next_tendency": "下一步倾向"
}
```

## foreshadowing 建议结构

```json
{
  "id": "clue_001",
  "content": "伏笔内容",
  "first_appeared_in": "第几章/场景",
  "visible_to_reader": true,
  "known_by_characters": [],
  "intended_payoff": "预期回收方式",
  "payoff_deadline": "建议回收章节",
  "status": "planted",
  "risk": "low"
}
```

`status` 推荐取值：

```text
planted | reinforced | paid_off | abandoned
```

## timeline event 建议结构

```json
{
  "event_id": "ch_xxx_001",
  "chapter_id": "ch_xxx",
  "chapter_number": 1,
  "chapter_title": "第一章",
  "event_index": 1,
  "event": "发生了什么",
  "location": "地点",
  "characters": ["角色A"],
  "cause_and_effect": "因果说明",
  "created_at": "ISO datetime"
}
```

## Checkpoint 规则

每次确认叙事状态写回时生成：

```text
state_before_*.json
state_update_*.json
state_after_*.json
state_diff_*.patch
manifest_*.json
```

原则：

1. `before` 是写回前完整状态。
2. `update` 是章节建议增量。
3. `after` 是合并后的完整状态。
4. `diff` 用于人工审阅。
5. rollback 不覆盖历史，会新增一个 rollback checkpoint。

## 数据库存储边界

当前 PostgreSQL 仅承接长篇时间线表：

```text
novel_timeline_events
```

配套 migration 草案：

```text
backend/migrations/001_create_novel_timeline_events.sql
```

运行时由 `LongformTimelineStore.ensure_schema()` 自动执行同等建表逻辑；migration 文件用于人工审阅、生产库预建表或后续接入 Alembic 等迁移工具。

当前写读策略：

1. `TimelineRepository.append_chapter_events()` 先写文件 JSON，再写 PostgreSQL。
2. `TimelineRepository.get_project_events()` 优先读取 PostgreSQL；数据库不可用或无数据时回退文件 JSON。
3. 文件兜底路径仍为：

```text
backend/uploads/novel_projects/<project_id>/memory/longform/timeline_db.json
```

其余项目、章节、checkpoint 仍以文件存储为主。后续迁移到数据库时，应保持 `NarrativeState` schema 不变，在 Repository 层适配存储实现。

## Repository 边界

Novel API 已经通过 Repository 门面访问存储：

```text
backend/app/repositories/novel_project_repository.py
backend/app/repositories/chapter_repository.py
backend/app/repositories/checkpoint_repository.py
backend/app/repositories/timeline_repository.py
```

当前只有 `TimelineRepository` 已经接入 PostgreSQL-first / file fallback。`NovelProjectRepository`、`ChapterRepository`、`CheckpointRepository` 仍委托文件型 Manager；后续 PostgreSQL 迁移时应优先替换 Repository 实现，而不是让 API 直接写 SQL。

## 角色卡复核历史

角色卡人工编辑会生成独立历史，便于比较 AI 原稿与人工修订，也支持后续回滚：

```text
backend/uploads/novel_projects/<project_id>/memory/character_reviews/
├── review_<timestamp>.json
├── characters_before_<timestamp>.json
├── characters_after_<timestamp>.json
└── characters_diff_<timestamp>.patch
```

接口：

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/novel/project/<project_id>/characters/reviews` | 列出角色卡复核历史 |
| GET | `/api/novel/project/<project_id>/characters/review/<review_id>` | 读取复核 manifest，可选 `include_state=true` |
| GET | `/api/novel/project/<project_id>/characters/review/<review_id>/diff` | 查看 before/after diff |
| POST | `/api/novel/project/<project_id>/characters/review/<review_id>/rollback` | 回滚到 `before` 或 `after` |

回滚本身也会追加一条新的 `operation=rollback` 复核历史，不覆盖旧记录。
