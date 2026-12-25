# 写作库的备份、迁移与回滚

**先退出桌面程序或停止写作服务，等待后台任务退出。不要删除 `fateloom.sqlite3`。** 新桌面库用 SQLite，数据库、`.fateloom-library` 标记、素材目录必须成套保留。旧文件库在 `auto` 下继续使用原文件。PostgreSQL 使用同一个写作数据模型，元数据和原始附件分开保存。

## Windows 备份

在 `FateLoom.exe` 所在目录打开 PowerShell。普通版使用下面的路径，WebView2 试验版请将 `FateLoom` 数据目录名改为 `FateLoom-WebView2-Experimental`。离线工具随程序提供。完整本机备份还可在退出程序后复制整个 `uploads`，包括隐藏文件。

```powershell
$env:FATELOOM_DATA_DIR = Join-Path $env:LOCALAPPDATA 'FateLoom'
$env:FATELOOM_LOG_DIR = Join-Path $env:FATELOOM_DATA_DIR 'logs'
$engine = Join-Path $PWD 'resources\engine'
$python = Join-Path $engine 'runtime\python.exe'
$tool = Join-Path $engine 'backend\library.py'
$zip = Join-Path $env:USERPROFILE (Get-Date -Format "'FateLoom-'yyyyMMdd-HHmmss'.zip'")
& $python -I -B -X utf8 $tool backup $zip
if ($LASTEXITCODE) { throw '备份未完成' }
& $python -I -B -X utf8 $tool verify $zip
```

要恢复到独立的新目录，在同一窗口运行以下命令。保留原目录，先核对副本。目标已存在时会停止。

```powershell
$new = Join-Path $env:FATELOOM_DATA_DIR 'uploads-restored'
& $python -I -B -X utf8 $tool restore $zip $new --to sqlite
```

停机后把原 `uploads` 改名为 `uploads-old`，再把校验通过的新目录改名为 `uploads`。如设置过旧的外部图谱或时间线，请先按下文合并并关闭旧配置。重新启动，核对作品数、最近一章、草稿、版本、素材和时间线。回滚时再次停机，将新库另存，恢复旧目录名、旧配置和对应程序。切换后产生的新稿要单独留存。

## 源码版及跨数据库迁移

在 `backend` 目录运行，使用项目 Python 环境。示例为互相独立的操作，每次使用新的 ZIP 或目标目录。将备份和恢复目标放在仓库外。`--uploads` 指向源 `uploads` 本身。

```sh
python library.py --uploads uploads backup "$HOME/book.zip"
python library.py verify "$HOME/book.zip"
python library.py restore "$HOME/book.zip" "$HOME/restored" --to sqlite
python library.py --uploads uploads migrate "$HOME/migrated" --backup "$HOME/pre-migration.zip" --to sqlite
```

- `--to files` 可导出兼容文件库。`--to postgres` 需要预先配置 `FATELOOM_TARGET_DATABASE_URL` 或 `FATELOOM_DATABASE_URL`，使用**新的空库**和新目录。通过受保护的环境变量提供连接参数。切换时同时指向目标数据库及其新附件目录。不要把同一数据库挂载给两个服务进程。
- 早期独立 PostgreSQL 时间线和 `LOCAL_GRAPH_DIR` 自定义图谱需先停机，另存源目录和数据库，用副本比对旧表 `novel_timeline_events` 与各作品 `memory/longform/timeline_db.json`，将需要的事件合并到副本，将图谱复制到副本 `local_graphs`。有冲突时保留两份原件。确认后只在迁移进程设置 `FATELOOM_STORAGE=files`、`TIMELINE_DATABASE_URL=none`、`LOCAL_GRAPH_DIR` 为空，再迁移副本。工具不会替你选择冲突版本。
- 历史文件缺失、孤立章节、非法 ID 或格式错误时停止导入。不要为了通过校验删除原件。SQLite 还会做完整性检查。若 PostgreSQL 在提交期间断连，先检查目标库和目标目录，重试时使用新的空目标。

## Docker 写作库

以下命令从仓库根目录运行，适用于 Linux 默认 Compose。保留 PostgreSQL 服务。不要执行 `down -v`。在受限的目录中为每次备份选择新文件名。

```sh
mkdir -m 700 -p "$HOME/FateLoom-backups"
docker compose stop fateloom
docker compose run --rm --no-deps -T -v "$HOME/FateLoom-backups:/output" -e OWNER="$(id -u):$(id -g)" fateloom sh -ec 'python library.py backup /output/library.zip && chown "$OWNER" /output/library.zip'
docker compose start fateloom
```

如需在 Linux 本机验证恢复为可写的 SQLite 库，可让容器用当前用户运行。此操作不会切换服务器。

```sh
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" -e FATELOOM_DATA_DIR=/tmp -e FATELOOM_LOG_DIR=/tmp -v "$HOME/FateLoom-backups:/output" fateloom python library.py restore /output/library.zip /output/desktop --to sqlite
```

恢复成独立的 PostgreSQL 服务时，为新 Compose 项目准备单独的配置文件、空数据库卷和新目录。先只启动 `postgres`。例如用以下命令还原写作数据，目标目录在 `/output` 下。将新项目的 `FATELOOM_UPLOADS_PATH` 改为 `$HOME/FateLoom-backups/server` 对应的宿主机绝对路径，确认端口空闲后再启动应用。

```sh
docker compose -p fateloom-recovery up -d --wait postgres
docker compose -p fateloom-recovery run --rm --no-deps -T -v "$HOME/FateLoom-backups:/output" fateloom python library.py restore /output/library.zip /output/server --to postgres
```

## 范围与隐私

ZIP v1 包含作品、章节、草稿、版本、人物、检查点、时间线、图谱、写作任务状态、项目内原始附件及文风资料。逐文件校验路径、大小和 SHA-256。**ZIP 未加密，校验不能证明来源。只恢复可信备份。** 不包含 `.env`、日志、外部图谱目录、独立旧时间线、推演工作目录或服务器配置卷。完整整机恢复还需在停写后另存 PostgreSQL 数据库转储、完整 `uploads`、配置和密钥。不要把这些文件提交到 Git。
