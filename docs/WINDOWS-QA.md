# Windows 桌面版验收

[Windows desktop 工作流](../.github/workflows/windows.yml) 使用 GitHub 托管的 `windows-2025` 运行器。手动构建可选择 `writing`、`full` 或 `both`。手动构建和 `main` 推送只生成测试产物。版本标签的发布准备还要求前后端测试、两个版本的构建与升级作业全部通过。

## 安装、重开与卸载

每个版本使用两台独立的临时运行器，全部使用合成中文素材。程序目录和书库目录分开，路径包含中文及空格。请勿在个人电脑上运行安装、覆盖或卸载脚本。

1. 构建作业全新安装候选版，调用一次 `check_credentials.py` 验证临时凭据的迁移、重开、轮换和清理。随后用随附解释器检查 PDF、SQLite、窗口授权、导入及备份恢复，并在安装目录的临时副本中运行窗口测试。
2. 升级作业下载同一工作流运行中对应版本的产物，验证产物摘要及安装程序和 ZIP 的 SHA-256。`test_upgrade.py` 只在 GitHub 托管的 Windows 环境中执行安装流程，遇到已有的 Writing 或 Full 用户安装登记即停止。基线固定为 [v0.1.0](https://github.com/jimohuaxue/FateLoom/releases/tag/v0.1.0) 的同版安装程序，下载地址和两个 SHA-256 固定在[脚本](../scripts/windows/test_upgrade.py)中。校验失败立即停止。
3. 用旧版随附 Python 建立全新 SQLite 书库，导入 `北岸 来信.txt`，保存两次修改，再留下独立的未采纳暂存稿。旧版重开后，在同一目录覆盖安装更高版本，核对注册的目录、版本、程序包标识和推演依赖。升级前后均通过随附 Python 及临时副本中的 Electron 首页回读同一书库。
4. 执行该目录下唯一的 Inno 卸载程序，核对卸载登记、主程序、随附 Python 和卸载程序均已移除。在任何新进程打开书库前，先以只读模式验证 SQLite 完整性、每条文档的键、类型和内容，以及附件的相对路径与原始字节。
5. 解压候选 ZIP，对比安装版和免安装版的主程序、Electron 入口与版本文件、Python、窗口服务器及前端入口的 SHA-256。用免安装版回读同一书库，再次比对完整快照。窗口测试另开临时书库，重复编辑、保存、导出、重开及强退恢复流程。

## 完整版的推演验收

完整版安装后会额外执行 `scripts/windows/check_simulation.py`。测试脚本在安装目录之外运行，先下载并校验公开的 tiktoken 分词数据，再使用安装版解释器、CAMEL 和 OASIS 启动本地模拟 Reddit。它只连接临时回环地址上的固定模型响应，使用虚构角色，不需要真实密钥。测试要求同一角色的两条初始帖子均在第 0 轮写入，第 1 轮只计一条新动作，数据库和动作日志一致。安装包不附带这个测试脚本或分词缓存。

真实模型验收另行执行。首次使用时分词表、Twitter 推荐模型可能需要网络下载。当前以 `deepseek-` 开头的模型会在模拟动作的工具定义中使用 `strict=false` 以兼容不支持严格工具格式的服务。请使用支持工具调用的模型。角色请求失败或没有返回工具动作时会报告推演失败，模型主动选择不行动仍属于有效动作。排查时先检查 `run-status`，不要公开上传包含角色信息或服务商错误正文的原始日志。

## 读懂失败记录

只有临时副本的 Electron 主进程、窗口服务器和页面加载观察代码。每轮使用新报告目录。工作流输出轮次、耗时、退出码、预设阶段名及有限的错误类别，窗口只分 `window` 和 `dialog`。不得上传临时书库、原始日志、窗口标题、异常正文、握手串、`.env` 或凭据。

| 轮次 | 必须达到的结果 |
| --- | --- |
| `0`、`1` | 完成 `home → editor → writing → done`。第一轮以离线响应验证选段改写、撤销、导出隔离和记忆提取。确认前不写入记忆，第二轮先核对上次保存的正文与记忆记录。正常关窗时还要收到 `engine-exit-ok` 且 Electron 退出码为零。 |
| `2` | 四个模拟模型请求均已阻塞，角色卡进度为 50%，收到 `armed` 后只强停该测试进程树。 |
| `3` | 收到 `recovered`，重开时无自动请求，四个按钮各自仅重试对应阶段，原稿、叙事字段、暂存稿和历史保留。 |
| `4` | 旧版、升级版和免安装版各自显示 SQLite 首页，在原窗口授权下只读核对项目、正文、暂存稿、版本数和附件名。 |

发生超时时，按顺序检查 `main`、`window`、`splash`、`spawn`、`nonce-read`、`app-created`、`engine-ready`、`page-loaded` 和 `home`。`nonce-read` 只记录校验已通过。`engine-ready` 表示 Electron 收到就绪消息。页面载入完成后仍需界面信号。记录失败轮次、最后阶段、系统版本、提交、版本和作业链接。重跑时保留两次结果。

完整版曾在[首次作业](https://github.com/jimohuaxue/FateLoom/actions/runs/51793184332/job/160119078677)正常保存后第二次启动出现 `Error` 窗口，70 秒内未收到 `home`，当时尚未开始强退测试。[相同提交的重跑](https://github.com/jimohuaxue/FateLoom/actions/runs/51793184332/job/160122982673)在另一台运行器通过，根因仍待复现。

## 本地回归和验收范围

在 `backend` 目录运行 `python -m pytest -q tests/test_upgrade.py tests/test_electron_workspace.py tests/test_windows_release.py tests/test_desktop_runtime.py tests/test_model_credentials.py`。有本地 `v0.1.0` 标签时会额外验证该提交的旧源码建库与当前源码重开。测试不下载或启动安装器。在仓库根目录用 `actionlint .github/workflows/windows.yml` 校验工作流。

Windows Server 2025 的结果只覆盖相应运行器。Windows 10 和 11 x64 仍需分别在无预装开发工具的普通账户、中文用户名下验收默认安装路径、默认书库、连续重开、关窗后进程退出及卸载保留作品。使用可丢弃环境和授权测试素材，升级前先[备份书库](BACKUP.md)。真实模型调用另行验收。
