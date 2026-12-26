# FateLoom 开发计划

先让作者敢把整本书交给织命录，再把安装包做小。下面按优先级排列，勾选前要能复现验收结果。这里没有承诺发版日期或安装包大小。

## P0 · 发布下个 Windows 版本前

- [x] **增加[升级和卸载回归](docs/WINDOWS-QA.md)。** `954ceb9` 在 Windows Server 2025 上通过[写作版](https://github.com/jimohuaxue/FateLoom/actions/runs/51882759432/job/160407370289)和[完整版](https://github.com/jimohuaxue/FateLoom/actions/runs/51882759432/job/160407370317)升级。两版均从 `v0.1.0` 升级到 `0.1.1` 候选版，回读正文、版本、暂存稿和附件，卸载后用免安装包再读。测试副本只记录启动阶段和预设异常类别。
- [ ] **在 Windows 10 / 11 x64 上验收安装与升级。** 用不装 Python、Node、Docker 的普通账户，测试安装版、免安装版、中文用户名和含空格路径。导入一份中文素材，改稿后关窗再开，升级后对比正文、暂存稿和版本记录。卸载保留作品，退出不残留后台进程。记录系统版本和失败日志，日志先脱敏。
- [x] **为 [#1](https://github.com/jimohuaxue/FateLoom/issues/1) 增加桌面端中断测试。** [写作版](https://github.com/jimohuaxue/FateLoom/actions/runs/51793184332/job/160119078926)和[完整版](https://github.com/jimohuaxue/FateLoom/actions/runs/51793184332/job/160122982673)已在 Windows Server 2025 运行器上验证。测试使用独立书库和模拟模型，在图谱、角色卡（50%）、叙事配置、章节重生成进行中强制退出。重开后点击前没有模型请求，四个按钮各自只重试对应环节，正文、历史版本、另一章暂存稿与角色目标均保留。[双数据库回归](https://github.com/jimohuaxue/FateLoom/actions/runs/51793188519)覆盖 SQLite 和 PostgreSQL。
- [ ] **定位完整版偶发重开失败。** [第一次运行](https://github.com/jimohuaxue/FateLoom/actions/runs/51793184332/job/160119078677)在正常保存后第二次启动出现 `Error` 窗口，70 秒内未进入首页，尚未开始强退测试。相同提交 `90f7696` 在另一台运行器通过。后续应为隔离测试补充脱敏启动诊断，并在 Windows 10 / 11 上重复验证。
- [x] **提供[密钥迁移](docs/MODEL_KEYS.md)和服务器只读文件配置。** 新桌面密钥写入 Windows 凭据管理器。旧配置先复制并回读，再单独确认清理。设置接口只返回掩码。构建与发布检查拒绝混入配置、测试脚本、日志和本地书库。
- [x] **在原生 Windows 记录两版凭据验证结果。** Windows Server 2025 的[写作版](https://github.com/jimohuaxue/FateLoom/actions/runs/51882759432/job/160405764339)和[完整版](https://github.com/jimohuaxue/FateLoom/actions/runs/51882759432/job/160405764637)都使用随包解释器和一次性凭据通过了迁移、重开、轮换、清理和本地文件检查。
- [x] **[离线备份与恢复](docs/BACKUP.md)。** 写作库可在文件、SQLite 和 PostgreSQL 间迁移。备份不含 `.env` 和日志，恢复到新目录。
- [x] **隔离 Windows 与镜像发版。** 桌面标签只发布两版 Electron 安装程序、免安装包、源码与校验值。独立 Docker 标签不参与桌面发版。

## P1 · 让日常写作更轻、更可控

- [x] **分离安装依赖。** 默认 `uv sync` 和 Windows 写作版不安装推演栈，完整版使用 `--extra simulation` 或 `--edition full`。缺少运行时时保留历史和小说剧情分支。
- [ ] **验收两种构建的真实模型流程。** 先画清依赖边界，确认哪些入口会加载 OASIS、CAMEL、PyTorch 和向量模型。只装写作版也应能导入、建图、生成角色、写作、审稿和导出。未安装推演组件时说明下载大小和用途，不在后台静默安装。
- [x] **确定 Windows 桌面框架。** 根据[同机实测](https://github.com/jimohuaxue/FateLoom/actions/runs/51750686963)，仅保留 Electron 桌面版。写作版和完整版共享窗口、数据与发版流程。
- [x] **统一写作存储。** 新桌面库默认使用 SQLite，Compose 使用 PostgreSQL。旧文件库支持可重建的检索索引，SQL 书库只使用选定的主库。
- [ ] **用授权长篇实稿复核迁移。** 在副本上检查人物、时间线、草稿、正文和章节历史。SQL 库不允许按缓存删除。继续验证升级中断和旧版外部时间线冲突。
- [x] **[按章估算费用](docs/CHAPTER-USAGE.md)。** 支持本书默认模型、分阶段模型和单价，记录输入输出 token、重生成和分场景重试。未知费用单列，按币种合计，达到预算后提示。真实费用以服务商账单为准。

## P2 · 长篇连续性与编辑体验

- [x] **[按揭示章追踪角色记忆](docs/CONTINUITY.md)。** 用含化名、倒叙和秘密的样书验证角色、来源修订、揭示时间和回滚。生成与对话按章节取用记录，角色对话只加入该角色已知的条目。
- [x] **给伏笔和设定冲突提供原文依据。** 按角色、类型和主题比对作者录入的记录，跟踪埋下、推进、回收和放弃。可跳转到原句、接受或忽略冲突。只比较同一角色、类型和主题的记录。
- [x] **[选段改写与逐段采纳](docs/SELECTION-REWRITE.md)。** 保留选区外内容、空行和缩进。撤销、网络中断、输入法组词、切章和多窗口冲突由回归测试覆盖。整书导出只读已保存正文。
- [x] **[从本章提取候选](docs/CONTINUITY.md)。** 作者主动调用，候选绑定原文和修订，提交前可以核对或忽略。
- [x] **[检索前文摘录](docs/PASSAGE-RECALL.md)。** 规划、起草按本章目标在已保存的前文中检索。限制每次附加字符数，允许关闭。
- [x] **审校失败保留正文。** JSON 截断时标记未完成项。记录已返回的用量，缺失的用量仍显示未知。
- [ ] **继续验证篇幅控制。** 大模型可能超过目标字数。对不同服务分别记录正文实际长度、审校耗时和调用费用。

## 回归检查

- 后端：在 `backend/` 运行 `uv sync --frozen --group dev`、`uv run pytest -q`。
- 前端：在 `frontend/` 运行 `npm ci`、`npm test`、`npm run build`。
- 桌面：按 [Windows 构建说明](WINDOWS-DESKTOP.md) 检查独立数据目录、素材导入、重开和退出。离线测试与真实模型验收分别记录；后者只用获准的测试素材和预算。
