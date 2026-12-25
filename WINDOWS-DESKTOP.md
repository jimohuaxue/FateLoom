# 织命录 · Windows x64 桌面试用版

本文介绍 Electron 独立窗口版，入口是 `desktop/main.cjs` 和 `backend/window_server.py`。它与旧的 PyInstaller 浏览器启动器分开构建。仓库提供源码和打包脚本，不含预编译的 Windows 程序。默认构建不签名。再分发时请提供对应版本的源码，保留 AGPL-3.0 和 NOTICE，并复核第三方组件的许可。

## 运行

- 安装或完整解压。运行 `FateLoom.exe`。参考 `desktop/使用说明.txt`。
- 使用 Electron 45.8.2、CPython 3.12.16 和仓库的 `backend/uv.lock`。默认写作版不包含 CAMEL、OASIS 和 PyTorch；完整版包含这些依赖，不捆绑模型权重或服务商密钥。需要可用的 OpenAI 兼容服务才能调用模型。数据目录 `%LOCALAPPDATA%\FateLoom`，与安装目录分离。程序会启动本地子进程，使用 127.0.0.1 临时端口，只向本窗口的同源请求开放接口。退出后通过管道 EOF 关闭服务。新库默认使用 SQLite，旧库继续按文件模式工作。参见[备份和迁移](docs/BACKUP.md)与[WebView2 试验版](spikes/webview2/README.md)。
- 试用版实现了 Electron 菜单、启动画面、窗口内配置入口。关闭窗口前请先等待写作或模拟任务完成。不同安装实例共用一份用户数据，升级前请做好备份。

## 从 GitHub Actions 下载

推送到 `main` 后，[Windows desktop](https://github.com/jimohuaxue/FateLoom/actions/workflows/windows.yml) 会并行构建两个 x64 版本。也可在该页面点 **Run workflow**，选择 `both`、`writing` 或 `full`。选择前两者时，可额外勾选 `webview2` 构建独立试验包。此选项默认关闭。

登录 GitHub，在成功的运行记录下方找到 **Artifacts**。选 `FateLoom-writing-Windows-x64` 或 `FateLoom-full-Windows-x64`，解压后可见安装程序、免安装 ZIP、同一提交的源码 ZIP 和 `SHA256SUMS.txt`。构建产物保留 14 天，未经代码签名。请对照该次运行摘要中的 SHA-256 值核验下载。工作流使用临时目录测试安装和后端重启，不调用付费模型，也不发布 Release。

## 从源码重新构建

请从干净目录构建，不要放入 `.env`、本地素材、密钥或用户数据。工具要求：Python 3.12、uv、Node 22+ 和 npm。建议将构建目录放在较短的路径，并保证至少 6 GB 余量。由 `build_desktop.py` 调用 `uv` 解析锁定的 Windows 依赖、编译前端、准备 Python、验证 Electron 下载、写入图标、运行冒烟测试并创建 ZIP。若需要安装包，可使用 Inno Setup 6.7.4 的 `ISCC.exe`。在仓库根目录的 PowerShell 中执行：

```powershell
# 写作版（默认），不需要社交推演运行时
python scripts/windows/build_desktop.py C:\FLWrite --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
# 完整版
python scripts/windows/build_desktop.py C:\FLFull --edition full --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

输出文件名以 `Writing` / `Full` 区分。安装版默认分目录安装，使用同一个作品目录，请勿同时编辑。写作版构建时只从锁定的 Windows scikit-learn wheel 提取 PyMuPDF 需要的 `msvcp140.dll`，不把 scikit-learn 装入写作版。社交推演首次运行仍可能需要下载模型。

仅需免安装目录及 ZIP 时去掉 `--iscc`。输出目录必须此前不存在。Linux 交叉打包时，先在执行构建脚本的 Python 3.12 中安装 Flask、flask-cors、OpenAI、PyMuPDF、charset-normalizer、chardet、python-dotenv、pydantic、psycopg2-binary，然后不带 `--iscc` 构建。需要安装包时在 Windows 上执行 `ISCC.exe /O<输出目录> /DStage=<构建目录>\FateLoom /DTranslation=<构建目录>\zh.isl <构建目录>\setup.iss`。也可隔离使用 Wine 并改为相应盘符。注意桌面版构建不会读取旧的 `backend/fateloom-desktop.spec`。

## 验证

- `cd backend`，安装测试依赖后执行 `python -m pytest -q`。从项目根目录运行旧测试可能找不到 `app`。
- `python scripts/windows/test_window.py C:\FLBuild\FateLoom\resources\engine`：在临时目录创建中文项目、导入文本、验证设置、重新打开、验证退出，不调用大型模型。
- 只有从可信来源获得的完整包才能用于运行。未在原生 Windows 实机上验证，安装和桌面启动使用 Linux 上的隔离 Wine 环境测试。测试范围不包括外部模型计费调用、完整社会仿真或 PostgreSQL。
