# FateLoom / 织命录 API 概览

## 0.2.0 写作接口

- [选段改写](SELECTION-REWRITE.md)使用 `POST /api/novel/chapter/<chapter_id>/rewrite`。结果只供预览，须由作者采纳后另行保存。
- [前文摘录](PASSAGE-RECALL.md)通过生成请求的 `chapter_request.recall_chars` 调整。它限制每条提示中额外附加的摘录字符数，设为 `0` 关闭。
- `POST /api/novel/project/<project_id>/continuity/suggest` 根据已保存的正文返回最多 8 条候选。候选须经作者核对后才能提交到记忆列表。
- 生成的章节与任务结果会用 `incomplete_steps` 列出未完成的后处理。正文已生成不代表每个审校步骤都成功，显示 `status: incomplete` 时请人工复核。

- `GET /api/settings` 返回各密钥的来源和只读状态。桌面版通过 `POST /api/settings/credentials/copy` 和 `POST /api/settings/credentials/cleanup` 分步[迁移旧密钥](MODEL_KEYS.md)。后者必须单独传入 `confirm: true`。这两步都无需在请求中发送密钥本身。
- [模型选择与费用](CHAPTER-USAGE.md)支持 `GET`、`PUT /api/novel/project/<project_id>/pricing`，以及 `GET /api/novel/chapter/<chapter_id>/usage`。调用 `/api/novel/simulate` 时传入 `chapter_id` 才能计入章节。指定的章节须属于当前项目。
- [角色记忆和伏笔](CONTINUITY.md)使用 `/api/novel/project/<project_id>/continuity`。写入须携带列表版本，新增或编辑还要核对已保存章节的修订时间和原文。冲突处理独立于正文与叙事写回。

Backend 默认地址：`http://localhost:5003`

> 本文档记录当前 Flask route 实际暴露的接口。接口统一返回 JSON，常见结构为：
>
> ```json
> { "success": true, "data": {} }
> ```
>
> 失败时通常返回：
>
> ```json
> { "success": false, "error": "错误信息" }
> ```
>
> 关键写接口已接入 Pydantic 入参校验。参数类型错误会返回 `400`：
>
> ```json
> { "success": false, "error": "请求参数校验失败", "details": [] }
> ```

## 1. Health

| Method | Path | 用途 |
|---|---|---|
| GET | `/health` | 后端健康检查 |
| GET | `/api/system/capabilities` | `data.social_simulation` 为布尔值。只检查本地包，不访问模型或数据库，不代表模型已配置。 |
| GET | `/api/system/ready` | 返回 `status` 和 `storage`，存储类型为 `sqlite`、`postgres` 或 `files`。SQL 库不可读或附件目录标识不匹配时返回 503。仅检查存储连接，文件模式仅表示服务已启动。 |

写作版下，`/api/simulation/` 的 `create`、`prepare`、`start` 和实时访谈 POST 返回 `409`，错误码为 `simulation_not_installed`。历史、清理与 `/api/novel/simulate` 不依赖该扩展。

`GET /api/novel/project/list?summary=1&q=纸灯笼` 按字面检索书名、题材、设定、人物名、章节标题、已保存正文和本地时间线；返回匹配的书籍摘要，不返回原文。非摘要接口仍只查书籍元数据。索引不可用时直接读取本地文件。

## 2. Settings

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/settings` | 读取当前 LLM 设置，密钥脱敏 |
| POST | `/api/settings` | 保存 LLM API Key / Base URL / Model |
| POST | `/api/settings/fetch-models` | 从 OpenAI-compatible provider 拉取模型列表 |

## 3. Graph

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/graph/project/<project_id>` | 获取图谱项目详情 |
| GET | `/api/graph/project/list` | 列出图谱项目 |
| DELETE | `/api/graph/project/<project_id>` | 删除图谱项目 |
| POST | `/api/graph/project/<project_id>/reset` | 重置图谱项目状态 |
| POST | `/api/graph/ontology/generate` | 上传材料并生成 ontology |
| POST | `/api/graph/build` | 基于 ontology 构建本地图谱 |
| GET | `/api/graph/task/<task_id>` | 查询任务状态 |
| GET | `/api/graph/tasks` | 查询任务列表 |
| GET | `/api/graph/data/<graph_id>` | 获取图谱数据 |
| DELETE | `/api/graph/delete/<graph_id>` | 删除图谱 |

## 4. Simulation

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/simulation/entities/<graph_id>` | 读取图谱实体 |
| GET | `/api/simulation/entities/<graph_id>/<entity_uuid>` | 读取单个实体详情 |
| GET | `/api/simulation/entities/<graph_id>/by-type/<entity_type>` | 按实体类型读取 |
| POST | `/api/simulation/create` | 创建模拟 |
| POST | `/api/simulation/prepare` | 准备模拟配置/profile |
| POST | `/api/simulation/prepare/status` | 查询准备进度 |
| GET | `/api/simulation/<simulation_id>` | 获取模拟详情 |
| GET | `/api/simulation/list` | 列出模拟 |
| GET | `/api/simulation/history` | 模拟历史 |
| GET | `/api/simulation/<simulation_id>/profiles` | 获取 profiles |
| GET | `/api/simulation/<simulation_id>/profiles/realtime` | 实时 profiles |
| GET | `/api/simulation/<simulation_id>/config` | 获取模拟配置 |
| GET | `/api/simulation/<simulation_id>/config/realtime` | 实时配置 |
| GET | `/api/simulation/<simulation_id>/config/download` | 下载配置 |
| GET | `/api/simulation/script/<script_name>/download` | 下载 runner 脚本 |
| POST | `/api/simulation/generate-profiles` | 生成 OASIS profiles |
| POST | `/api/simulation/start` | 启动模拟 |
| POST | `/api/simulation/stop` | 停止模拟 |
| GET | `/api/simulation/<simulation_id>/run-status` | 运行状态 |
| GET | `/api/simulation/<simulation_id>/run-status/detail` | 运行状态详情 |
| GET | `/api/simulation/<simulation_id>/actions` | action 日志 |
| GET | `/api/simulation/<simulation_id>/timeline` | 模拟时间线 |
| GET | `/api/simulation/<simulation_id>/agent-stats` | Agent 统计 |
| GET | `/api/simulation/<simulation_id>/posts` | 模拟 posts |
| GET | `/api/simulation/<simulation_id>/comments` | 模拟 comments |
| POST | `/api/simulation/interview` | 单个 Agent 访谈 |
| POST | `/api/simulation/interview/batch` | 批量访谈 |
| POST | `/api/simulation/interview/all` | 全员访谈 |
| POST | `/api/simulation/interview/history` | 访谈历史 |
| POST | `/api/simulation/env-status` | 查询模拟环境状态 |
| POST | `/api/simulation/close-env` | 关闭模拟环境 |

## 5. Report

| Method | Path | 用途 |
|---|---|---|
| POST | `/api/report/generate` | 异步生成报告 |
| POST | `/api/report/generate/status` | 查询报告生成任务 |
| GET | `/api/report/<report_id>` | 获取报告 |
| GET | `/api/report/by-simulation/<simulation_id>` | 按模拟获取报告 |
| GET | `/api/report/list` | 列出报告 |
| GET | `/api/report/<report_id>/download` | 下载报告 |
| DELETE | `/api/report/<report_id>` | 删除报告 |
| POST | `/api/report/chat` | 报告上下文问答 |
| GET | `/api/report/<report_id>/progress` | 报告进度 |
| GET | `/api/report/<report_id>/sections` | 报告章节列表 |
| GET | `/api/report/<report_id>/section/<section_index>` | 报告指定章节 |
| GET | `/api/report/check/<simulation_id>` | 检查模拟是否已有报告 |
| GET | `/api/report/<report_id>/agent-log` | Agent 日志 |
| GET | `/api/report/<report_id>/agent-log/stream` | Agent 日志流 |
| GET | `/api/report/<report_id>/console-log` | Console 日志 |
| GET | `/api/report/<report_id>/console-log/stream` | Console 日志流 |
| POST | `/api/report/tools/search` | 图谱搜索工具 |
| POST | `/api/report/tools/statistics` | 图谱统计工具 |

## 6. Novel

Novel API 已按职责拆分到 `backend/app/api/novel/`：

```text
projects.py     项目、材料上传、图谱构建
checkpoints.py  项目级 checkpoint/diff/rollback
state.py        narrative state、偏好、timeline、一致性检查
generation.py   角色、叙事配置、章节生成、chat、branch simulate
chapters.py     章节 CRUD、版本、日志、下载、章节级 checkpoint
schemas.py      Pydantic 请求/响应契约骨架
utils.py        共享工具与 legacy helper
```

### 6.1 Project

| Method | Path | 用途 |
|---|---|---|
| POST | `/api/novel/project` | 创建小说项目 |
| GET | `/api/novel/project/<project_id>` | 获取小说项目 |
| PUT | `/api/novel/project/<project_id>` | 更新世界观/角色/大纲/风格 |
| GET | `/api/novel/project/list` | 列出小说项目 |
| DELETE | `/api/novel/project/<project_id>` | 删除小说项目 |
| POST | `/api/novel/project/<project_id>/upload` | 上传小说材料 |
| POST | `/api/novel/project/<project_id>/build-graph` | 构建小说知识图谱 |

#### 书库、任务恢复与正文导出

- `GET /api/novel/project/list?q=灯塔&limit=20&offset=0&summary=1`：先搜索书名、题材、核心设定和主题，再按最近编辑降序分页。`summary=1` 返回卡片字段，按章节文件统计 `chapters_count` 和最近编辑时间。`count` 是本页条数，`total` 为匹配总数；另有 `has_more` 和 `unreadable`（无法读取的项目文件数）。
- `GET /api/novel/project/<project_id>`：检查准备任务；仍在运行则保留任务 ID。中断、失败或记录缺失时解除对应锁，返回 `task_failure: {stage, reason}`。`stage` 为 `graph`、`characters` 或 `config`。只在作者点击重试后重新提交；已有任务则返回 `reused: true`、`stage` 与原 `task_id`。重试从该阶段开头执行，不承诺恢复模型内部进度。
- `GET /api/novel/project/<project_id>/manuscript?format=txt|md`：下载按章节号排列的已保存正文。TXT 使用 UTF-8 BOM，Markdown 为 UTF-8。重生成期间导出上次保存的版本；跳过无正文的章节，不含暂存稿、日志或审稿意见。没有可导出的正文返回 422。

#### 审稿页暂存与并发编辑

`/api/novel/chapter/<chapter_id>/draft` 支持 `GET`、`PUT`、`DELETE`。每章一份 `recovery-draft.json`，与 `chapter.json` 和版本快照分开。`GET` 返回暂存稿或 `data: null`。`PUT` 需要 `title`、`summary`、`draft_text`、`base_updated_at`（打开时章节的 `updated_at`），以及上次暂存返回的 `saved_at`（首次为 null）。`DELETE` 通过 JSON 提交当前 `saved_at`。保存到正文的 `PUT /api/novel/chapter/<chapter_id>` 使用 `base_updated_at` 与 `draft_saved_at` 校验，成功后清除对应暂存。冲突返回 409，不自动覆盖另一窗口。旧客户端仍能使用原来的正文更新接口。

`POST /api/novel/chapter/<chapter_id>/regenerate` 应提交当前正文的 `base_updated_at`。版本过期、存在暂存稿或任务仍在执行时返回 409，且不会产生新版本或启动模型。为兼容旧客户端，省略该字段时不校验正文版本。请求结果不明时，先通过 `GET /api/novel/chapter/<chapter_id>` 读取 `generation_task_id`，不要自动重发生成请求。

任务在单个后端进程的线程内执行。重启后，未完成的任务会标为失败并清除进度。重新打开项目或章节时，`task_failure.reason` 或 `generation_failure` 会说明中断原因。读取状态不会重新调用模型，作者需手动重试。请勿让多个后端进程同时指向同一份作品目录。

### 6.2 Project Checkpoint

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/novel/project/<project_id>/checkpoints` | 项目 checkpoint 总览 |
| GET | `/api/novel/project/<project_id>/checkpoint/<checkpoint_id>` | checkpoint manifest，可选状态内容 |
| GET | `/api/novel/project/<project_id>/checkpoint/<checkpoint_id>/diff` | checkpoint diff |
| GET/POST | `/api/novel/project/<project_id>/checkpoint/compare` | 对比 current/before/after 状态 |
| POST | `/api/novel/project/<project_id>/checkpoint/<checkpoint_id>/rollback` | 回滚项目叙事状态 |

### 6.3 Narrative State

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/novel/project/<project_id>/narrative-state` | 获取叙事状态 |
| PUT | `/api/novel/project/<project_id>/narrative-state` | 更新叙事状态 |
| GET | `/api/novel/project/<project_id>/author-preferences` | 获取作者偏好 |
| PUT | `/api/novel/project/<project_id>/author-preferences` | 更新作者偏好 |
| GET | `/api/novel/project/<project_id>/timeline` | 长篇 timeline database |
| GET | `/api/novel/project/<project_id>/characters/reviews` | 角色卡复核历史 |
| GET | `/api/novel/project/<project_id>/characters/review/<review_id>/diff` | 角色卡复核 diff |
| POST | `/api/novel/project/<project_id>/characters/review/<review_id>/rollback` | 回滚角色卡到 before/after |
| GET | `/api/novel/project/<project_id>/next-chapter-recommendation` | 下一章推荐卡 |
| GET/POST | `/api/novel/project/<project_id>/chapters/consistency-check` | 章节连续性检查 |

SQL 模式下，`/timeline` 读取当前 SQLite 或 PostgreSQL 书库。确认章节时，叙事状态、检查点、时间线、章节和检索内容一起提交。数据库失联时不回退到其他数据源。仅旧版文件模式支持 `TIMELINE_DATABASE_URL` 镜像，迁移前应核对两份时间线。

### 6.4 Generation

| Method | Path | 用途 |
|---|---|---|
| POST | `/api/novel/project/<project_id>/characters/generate` | 生成角色卡 |
| POST | `/api/novel/project/<project_id>/narrative-config/generate` | 生成叙事配置 |
| GET | `/api/novel/project/<project_id>/narrative-config` | 获取叙事配置 |
| POST | `/api/novel/chapter/generate` | 生成章节 |
| POST | `/api/novel/chapter/chat` | 章节上下文对话 |
| POST | `/api/novel/simulate` | 分支推演 |

### 6.5 Chapter

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/novel/chapter/<chapter_id>` | 获取章节 |
| PUT | `/api/novel/chapter/<chapter_id>` | 更新章节并保存版本快照 |
| DELETE | `/api/novel/chapter/<chapter_id>` | 删除章节 |
| GET | `/api/novel/project/<project_id>/chapters` | 列出项目章节 |
| GET | `/api/novel/chapter/<chapter_id>/versions` | 列出章节版本 |
| GET | `/api/novel/chapter/<chapter_id>/version/<version_id>/diff` | 章节版本 diff |
| POST | `/api/novel/chapter/<chapter_id>/version/<version_id>/restore` | 恢复章节版本 |
| POST | `/api/novel/chapter/<chapter_id>/confirm-state` | 确认叙事状态写回 |
| GET | `/api/novel/chapter/<chapter_id>/agent-log` | 章节 Agent 日志 |
| GET | `/api/novel/chapter/<chapter_id>/checkpoints` | 章节相关 checkpoint |
| GET | `/api/novel/chapter/<chapter_id>/checkpoint-diff` | 当前章节 checkpoint diff |
| GET | `/api/novel/chapter/<chapter_id>/checkpoint-diff/<checkpoint_id>` | 指定 checkpoint diff |
| POST | `/api/novel/chapter/<chapter_id>/rollback-state` | 章节级状态回滚 |
| GET | `/api/novel/chapter/<chapter_id>/download` | 下载章节 Markdown |

### 6.6 Style Controller

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/novel/style/parser-capabilities` | 检查文风参考解析能力；返回 Calibre/kindleunpack 状态、安装建议、MOBI/AZW3/EQU 解析质量 |
| GET | `/api/novel/project/<project_id>/style-references` | 列出项目文风参考书 |
| POST | `/api/novel/project/<project_id>/style-references/upload` | 上传文风参考书；支持 TXT/MD/EPUB/PDF，MOBI/AZW3/EQU 依赖可选外部解析工具 |
| POST | `/api/novel/project/<project_id>/style-references/<reference_id>/analyze` | 分析单本文风参考，默认异步任务 |
| POST | `/api/novel/project/<project_id>/style-references/analyze` | 批量分析文风参考，默认异步任务 |
| DELETE | `/api/novel/project/<project_id>/style-references/<reference_id>` | 删除文风参考及其解析文本 |
| POST | `/api/novel/project/<project_id>/style/mix` | 按多本参考权重和滑杆参数生成候选文风配置 |
| POST | `/api/novel/project/<project_id>/style/preview` | 使用候选/当前文风生成短文本预览 |
| POST | `/api/novel/project/<project_id>/style/apply` | 应用候选文风到 `project.style` |
| GET | `/api/novel/project/<project_id>/style/history` | 列出文风应用/回滚历史 |
| GET | `/api/novel/project/<project_id>/style/history/<version_id>` | 读取单个文风历史版本 |
| POST | `/api/novel/project/<project_id>/style/history/<version_id>/rollback` | 回滚到文风历史版本的 before/after 状态 |

上传返回的参考书摘要会包含解析诊断字段：

```json
{
  "parse_mode": "calibre_epub | calibre_txt | kindleunpack | epub_zip | file_parser | binary_best_effort_low_confidence | failed",
  "parse_quality": "high | medium | low | failed | rejected",
  "parser_notes": ["低置信度解析或异常提示"]
}
```
## 7. API Schema 边界

Pydantic 契约位于：

```text
backend/app/api/novel/schemas.py
```

当前已接入校验的关键写接口包括：

```text
POST /api/novel/project
PUT  /api/novel/project/<project_id>
PUT  /api/novel/project/<project_id>/narrative-state
PUT  /api/novel/project/<project_id>/author-preferences
POST /api/novel/project/<project_id>/characters/generate
POST /api/novel/project/<project_id>/narrative-config/generate
POST /api/novel/chapter/generate
PUT  /api/novel/chapter/<chapter_id>
POST /api/novel/chapter/<chapter_id>/confirm-state
POST /api/novel/chapter/<chapter_id>/rollback-state
POST /api/novel/project/<project_id>/checkpoint/compare
POST /api/novel/project/<project_id>/checkpoint/<checkpoint_id>/rollback
POST /api/novel/chapter/chat
POST /api/novel/simulate
```

兼容策略：旧前端字段仍尽量保留，例如 `chat_history` 会映射到 schema 的 `history`。
