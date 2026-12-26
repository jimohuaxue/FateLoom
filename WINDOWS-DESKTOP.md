# 织命录 · Windows x64 桌面版

[直接下载写作版安装程序](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe) · [完整版、免安装 ZIP、源码和 SHA-256](https://github.com/jimohuaxue/FateLoom/releases/latest)

## 选择和使用

只需下载一个文件。日常创作选择 Writing；需要社交平台推演时选择 Full。双击安装程序或完整解压便携包后运行 `FateLoom.exe`。使用自备的兼容模型服务，可能产生费用。Windows 可能提示未知发布者，因为程序尚未签名。

两个版本均为 Electron 45.8.2 + 内置 CPython 3.12.16，分目录安装、共用 `%LOCALAPPDATA%\FateLoom` 书库。请勿同时编辑。关窗前等待任务完成；升级前先[备份书库](docs/BACKUP.md)。新版不主动迁移旧库。请勿分享含密钥的 `.env`。程序使用临时本机端口，通过窗口随机串校验请求，退出时关闭本地服务。

## 0.2.0 写作功能

审阅页支持[选段改写与逐段采纳](docs/SELECTION-REWRITE.md)以及从原文提取记忆候选。生成下一章时可以[调整前文摘录](docs/PASSAGE-RECALL.md)的长度。新密钥存入当前用户的 Windows 凭据管理器。已有 `.env` 的作者可以在设置中[分步迁移](docs/MODEL_KEYS.md)，确认清理前旧明文仍在。章节页面支持[设置分阶段模型和单价](docs/CHAPTER-USAGE.md)，审阅页可[记录角色记忆、跟踪伏笔并跳回原文](docs/CONTINUITY.md)。

两种版本都需要通过[凭据与升级验收](docs/WINDOWS-QA.md)。在临时 Windows 运行器上从 `v0.1.0` 覆盖安装，卸载后再用免安装包回读同一书库。Windows 10 和 11 普通账户仍需分别验证。

## 自动发版

1. 在 `desktop/package.json` 设置新的三段版本号。先把变更提交至 `main`，确认常规 CI 通过。桌面版本号将用于安装程序、可执行文件和压缩包。
2. 在干净、已与远端同步的 `main` 上执行以下命令。已有版本不可覆写。

```sh
version=$(node -p "require('./desktop/package.json').version")
git tag "v$version"
git push origin "refs/tags/v$version"
```

3. [Windows desktop](https://github.com/jimohuaxue/FateLoom/actions/workflows/windows.yml) 验证标签与版本号、提交来源、前后端测试和两个 Windows x64 构建。安装测试会验证导入、存储和备份恢复；界面测试在安装目录的临时副本中验证编辑、暂存、保存及导出。随后让图谱、角色卡、叙事配置和章节重生成同时停在模拟模型请求处，强制结束测试进程树。在中文路径下重开，确认用户点击前没有模型请求，四个按钮各自只重试对应阶段，并核对原稿、暂存稿与版本。全程不使用付费模型。
4. 只有版本标签触发的发布任务有 `contents: write` 权限。校验两个构建的 SHA-256、Electron 结构、版本、推演依赖与源码提交后，将已测试的文件原样改为稳定文件名并发布到 GitHub Releases。`releases/latest/download/` 的链接可跨版本复用；每个版本自己的链接由标签区分。若失败，检查失败步骤及已有草稿，不要移动已发布的标签。

普通 `main` 推送和手动构建只生成保留 14 天的 Actions 产物，不发布 Release。手动可选 `writing`、`full`、`both`。镜像发布独立使用 `docker-v*` 标签或手动触发。

## 从源码构建

从干净检出开始，勿放入密钥、素材或用户数据。需要 Python 3.12、uv、Node.js 22、npm 和足够的临时空间。制作安装程序需 Inno Setup 6.7.4。示例为 Windows PowerShell：

```powershell
python scripts/windows/build_desktop.py C:\FLWrite --edition writing --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
python scripts/windows/build_desktop.py C:\FLFull --edition full --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

目标目录须不存在。只打便携包可去掉 `--iscc`，也可用 `npm run build:windows`。将 `ISCC.exe` 加入 PATH 后可运行 `npm run build:windows:installer`。写作版从锁定的 Windows wheel 单独提取 PyMuPDF 需要的 `msvcp140.dll`，不包含整个 scikit-learn。完整版首次推演可能还需下载模型。

再分发时保留 AGPL-3.0、NOTICE、Electron 和 Chromium 许可，提供与二进制匹配的源码。仓库未包含安装程序本身。
