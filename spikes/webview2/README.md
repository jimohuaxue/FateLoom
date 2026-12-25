# 织命录 WebView2 实验版

独立构建的 Windows x64 便携原型。使用 WinForms、.NET Framework 4.8 和 Microsoft.Web.WebView2 1.0.4443.33。系统需要近期的 [Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。缺失时程序提示用户手动安装并退出，退出码为 2。未签名。默认 Electron 构建保持原样。

## 构建

从仓库根目录运行，使用 Python 3.11+ 和可信的、已解包的 Windows Electron 写作版。`SOURCE` 指向含 `FateLoom.exe` 和 `resources/engine` 的目录。`OUT` 必须为新目录。Linux 使用带 `4.8-api` 的 Mono 6.12，可用 `--mono-root` 指定临时解包的 Arch Mono 包根目录。Windows 路径使用系统 .NET Framework 4.8 自带的 Framework64 C# 编译器，尚未在 Windows 主机上验证。首次构建会从 NuGet 下载 SDK 并核对固定的 SHA-256。`--cache` 可指向已有 SDK 的暂存目录。

```sh
python3 -B spikes/webview2/build.py "$SOURCE" "$OUT" --mono-root "$TOOLS/mono-root" --cache "$TOOLS" --compare
```

默认完整复制 `resources/engine`，逐文件验证 ZIP 与原件。加入 `--refresh` 可从本次检出的 `backend`、`locales` 和已编译的 `frontend/dist` 重新暂存应用，仅复用原版的 `runtime`。前端变更时先执行 `npm run build --prefix frontend`。Python 依赖变更时，需要先用桌面构建脚本生成匹配的 Windows 运行环境。`--compare` 会将两种壳分别与同一份引擎打包，统一使用 ZIP Deflate 6。结果和 SHA-256 写入 `sizes.json`。

完整解压 `FateLoom-WebView2-win-x64.zip` 后运行 `FateLoom/FateLoom.exe`。`-shell.zip` 仅用于比较体积，缺少 Python 和应用资源。独立数据目录为 `%LOCALAPPDATA%\FateLoom-WebView2-Experimental`，包含作品、配置、日志和浏览器配置文件。实验版单实例运行。关闭窗口后会关闭引擎标准输入，最多等待 16 秒后强制停止。请先等写作任务完成。

## 验证

构建时自动执行协议测试和 PE、归档检查。在 Windows 上可从仓库根目录执行以下检查。请让 `test_window.py` 与引擎版本保持一致，当前 SQLite 断言需要刷新过的后端。最后一项仅在缺少 WebView2 Runtime 的临时账户执行。

```powershell
$engine = "$OUT\FateLoom\resources\engine"
& "$OUT\Checks.exe" $engine
& "$engine\runtime\python.exe" -I -B -X utf8 scripts/windows/test_window.py $engine
& "$engine\runtime\python.exe" -I -B -X utf8 spikes/webview2/check_missing_runtime.py "$OUT\FateLoom\FateLoom.exe"
```

`WebResourceRequested` 对所有资源类型和来源启用过滤，只向 `READY` 指定的 `http://127.0.0.1:<端口>/` 添加窗口随机串。其他请求返回 403，拒绝跨源主框架与子框架导航、外部协议、弹窗和权限申请。模型请求仍由 Python 发出。

## 包体积对照

以下数据基于同一份写作版快照，两个完整 ZIP 中的 3,914 个引擎文件逐字节相同。壳包含引擎目录以外的全部文件。WebView2 依赖系统提供的运行时，其磁盘占用未计入下载包。

| ZIP | Electron | WebView2 | 压缩体积降幅 |
| --- | ---: | ---: | ---: |
| 壳 | 151.431 MiB | 0.377 MiB | 99.75% |
| 便携包 | 194.308 MiB | 43.254 MiB | 77.74% |

## 结论与限制

交叉编译、协议和包体积验证通过。隔离 Wine 环境验证了随附 Python、授权与拒绝、中文项目导入、重启持久化、EOF 退出及缺失运行时提示。实机验收仍需在装有 WebView2 的 Windows x64 上确认首页和导出、重定向及子资源拦截、工作台关闭后无 Python 残留。未测内存或原生启动时间。尚未移植 Electron 菜单和启动画面。分发前请复核许可证并提供对应源码。
