<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./static/image/fateloom-logo-dark.svg" />
    <img src="./static/image/fateloom-logo.svg" alt="FateLoom / 织命录" width="560" />
  </picture>
</p>

<h1 align="center">织命录 FateLoom</h1>

<p align="center">
  <strong>面向虚构世界的叙事模拟引擎。</strong>
  <br />
  把故事变成知识图谱、角色智能体、社会模拟和命运报告。
</p>

<p align="center">
  <a href="./README.md">English</a>
  ·
  <a href="#快速开始">快速开始</a>
  ·
  <a href="https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe"><strong>下载 Windows 写作版</strong></a>
  ·
  <a href="https://github.com/jimohuaxue/FateLoom/releases/latest">所有版本</a>
  ·
  <a href="./TODO.md">开发计划</a>
  ·
  <a href="./NOTICE">署名说明</a>
</p>

<p align="center">
  <img alt="License" src="https://img.shields.io/badge/license-AGPL--3.0--only-black?style=for-the-badge" />
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-111827?style=for-the-badge&logo=python" />
  <img alt="Vue" src="https://img.shields.io/badge/Vue-3-111827?style=for-the-badge&logo=vuedotjs" />
  <img alt="Flask" src="https://img.shields.io/badge/Flask-API-111827?style=for-the-badge&logo=flask" />
</p>

---

## 织命录是什么？

织命录 FateLoom 是一个开源引擎，专注于 **虚构世界建模、角色命运推演、剧情发展预测**。

它可以读取小说、设定集、角色小传、大纲、世界观草稿等种子材料，将其转换为本地知识图谱；再基于图谱生成角色智能体，运行多 Agent 社会模拟，最终产出结构化预测报告或长篇章节。

```text
种子材料
  -> 本地知识图谱
  -> 角色智能体
  -> 多 Agent 社会模拟
  -> 命运预测报告
```

它适合回答这些问题：

- 这个虚构世界接下来可能发生什么？
- 如果注入一个新事件、冲突或约束，不同角色会如何反应？
- 哪些关系、暗线和隐藏力量正在推动故事进入下一个状态？
- 长篇创作中，如何维护角色、时间线、世界规则和文风连续性？

## 亮点

| 层次 | FateLoom 负责什么 |
| --- | --- |
| 世界记忆 | 从上传材料构建本地 JSON 知识图谱。 |
| 角色设计 | 基于图谱生成 persona、角色动机、行为倾向和社会位置。 |
| 社会模拟 | 安装可选推演组件后，基于 CAMEL-OASIS 运行多 Agent 推演。 |
| 报告生成 | 产出带图谱支撑的结构化剧情预测报告。 |
| 长篇创作 | 支持角色卡、叙事配置、章节生成、checkpoint 和 rollback。 |
| 文风控制 | 从参考书抽象文风特征，不复制原文表达。 |

## 章节编辑与连续性

- [选段改写](docs/SELECTION-REWRITE.md)提供逐段对照、选择采纳与撤销。采纳只更新暂存稿，整书导出读取已保存的正文。
- [角色记忆与伏笔](docs/CONTINUITY.md)支持从本章提取带原句的候选，作者核对后才入库。生成下一章时可按目标和人物[检索前文](docs/PASSAGE-RECALL.md)，摘录长度可以调整或关闭。
- 可按书和阶段[配置模型与计价](docs/CHAPTER-USAGE.md)，查看输入、输出和重试记录。桌面版通过[Windows 凭据管理器](docs/MODEL_KEYS.md)保存新密钥，服务器支持只读密钥文件。

## 继续写作与找回草稿

- **小说历史**：按书名、题材、核心设定或主题搜索。进入「继续创作」后，从章节目录打开旧稿；点 **TXT / MD** 导出按章排列的已保存正文。重生成期间仍可导出上一次保存的正文，不包含暂存稿或没有正文的空章。
- **章节审阅**：编辑标题、梗概和正文后，等到出现「草稿已暂存」即可离开。重开可预览、恢复或丢弃；**Ctrl+S / ⌘S** 保存到正文并保留旧版本。出现多窗口冲突时，先复制当前修改，再刷新核对。
- **中断后重试**：重开项目会检查已有任务，不自动重跑图谱、角色卡或叙事配置。失败可从当前阶段重试，可能再次消耗模型额度；重生成章节若失败，保留原稿。下一章建议改为按需获取。

暂存在当前后端的作品目录中，并非异地备份。迁移前请先退出程序并备份整个 `uploads` 数据目录。[接口与存储说明](docs/API.md#61-project)

## 产品模式

### 命运推演

适合用来探索故事未来、角色选择、阵营冲突和世界状态变化。

```text
种子材料
  -> ontology
  -> 图谱
  -> persona
  -> 模拟配置
  -> 社会模拟
  -> 预测报告
  -> 报告 / Agent 深度互动
```

### 长篇创作

适合生成章节，同时把连续性、人物状态和时间线显性维护起来。

```text
世界观 / 角色 / 大纲材料
  -> 故事图谱
  -> 角色卡
  -> 人工复核
  -> 叙事配置
  -> 章节生成
  -> 审稿 / checkpoint / rollback
```

## Logo 与品牌资产

- 中英文横版：[浅色背景](./static/image/fateloom-logo.svg) · [深色背景](./static/image/fateloom-logo-dark.svg)。文字已转为路径，无需安装字体。
- 独立徽标：[浅色背景](./frontend/src/assets/logo/fateloom-hero.svg) · [深色背景](./frontend/src/assets/logo/fateloom-hero-dark.svg)。
- [应用图标](./frontend/public/fateloom-icon.svg) · [简化图标](./frontend/public/favicon.svg)（16–48 px）。另提供 PNG、ICO 供桌面端和移动端使用。

## 项目架构

```text
FateLoom
├─ backend/        Python / Flask API，图谱、模拟、报告、小说服务
├─ frontend/       Vue 3 / Vite 前端界面
├─ locales/        前后端共享 zh/en 语言包
├─ static/image/   README 与公开文档品牌资产
├─ scripts/        工具脚本
└─ installer/      Windows 安装包定义
```

核心技术栈：

- Backend：Python、Flask、OpenAI-compatible LLM client
- Frontend：Vue 3、Vite、vue-i18n、D3
- Memory：默认本地 JSON 图谱存储
- Simulation：CAMEL-OASIS runner
- Packaging：Docker、Electron、Inno Setup

## 快速开始

### 环境要求

- Node.js 20.19+ 或 22.12+
- Python 3.11 或 3.12
- uv
- OpenAI-compatible LLM API key

### 安装依赖

```bash
npm run setup:all
```

默认是写作版：支持素材导入、知识图谱、角色卡、章节、审稿、剧情分支与导出，不安装 CAMEL、OASIS 或 PyTorch。需要社交平台推演时，另运行 `npm run setup:simulation`，再启动 `npm run dev`。只用 Python 时在 `backend/` 运行 `uv sync --locked --extra simulation`，或使用 `requirements-simulation.txt`。`uv sync --locked` 可切回写作版；切换前请先停止服务。Docker 镜像仍包含推演组件。

新桌面书库默认使用 SQLite，原有文件库继续按原格式运行。检索范围包括人物名、章节标题、已保存正文和时间线，不含恢复草稿。`uploads/fateloom.sqlite3` 是主库，请勿删除。参阅[离线备份、迁移与回滚](docs/BACKUP.md)。

### 配置

```bash
cp .env.example .env
```

编辑 `.env`：

```env
LLM_API_KEY=your_api_key_here
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL_NAME=qwen-plus

FLASK_PORT=5003
SECRET_KEY=change-me-to-a-random-secret

# 新库使用 SQLite。仅旧文件模式支持独立时间线。
FATELOOM_STORAGE=auto
TIMELINE_DATABASE_URL=none
```

### 启动

```bash
npm run dev
```

默认地址：

- 前端：`http://localhost:3000`
- 后端 API：`http://localhost:5003`

## 常用命令

```bash
npm run frontend             # 只启动前端
npm run backend              # 只启动后端
npm run build                # 前端生产构建
npm run setup:backend        # 同步后端依赖
npm run style:parser:check   # 检查参考书解析能力
```

## Windows EXE / 安装包

**第一次使用？[下载写作版安装程序（Windows x64）](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe)**。不需要登录 GitHub，也不需要安装 Python、Node.js 或数据库。

| 选择一个版本 | 安装版 | 免安装版 |
| --- | --- | --- |
| 写作版 · 小说创作、审稿、知识图谱、剧情分支 | [下载 EXE](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe) | [下载 ZIP](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Portable.zip) |
| 完整版 · 另含社交平台推演依赖 | [下载 EXE](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Full-Windows-x64-Setup.exe) | [下载 ZIP](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Full-Windows-x64-Portable.zip) |

双击安装程序，或完整解压 ZIP 后运行 `FateLoom.exe`。两版均使用 Electron，适用于 Windows 10/11 x64。首次打开请在设置中配置自己的模型服务，调用可能收费。两版使用同一书库，请勿同时编辑。升级前退出并[备份作品](docs/BACKUP.md)。

安装程序尚未签名，Windows 可能提示未知发布者。请从[官方发布页](https://github.com/jimohuaxue/FateLoom/releases/latest)下载并核对 [SHA-256](https://github.com/jimohuaxue/FateLoom/releases/latest/download/SHA256SUMS.txt)。[从源码构建与发版](WINDOWS-DESKTOP.md)。

## PostgreSQL 服务器

新部署先复制 `.env.docker.example` 为 `.env`，设置独立的 `POSTGRES_PASSWORD` 和 `SECRET_KEY`。不要覆盖已有配置。默认安装完整推演依赖，设置 `FATELOOM_EDITION=writing` 可只装写作版。已有数据请先按[迁移说明](docs/BACKUP.md)备份并导入新库。旧 PostgreSQL 时间线不会自动合并。

```sh
docker compose up -d --build --wait
curl http://127.0.0.1:3000/api/system/ready
```

访问 `http://127.0.0.1:3000`。Waitress 单进程提供页面和 API。主 Compose 的 PostgreSQL 16 仅在内部网络可见。原始素材挂载于 `FATELOOM_UPLOADS_PATH`，默认 `./backend/uploads`。设置卷 `server_settings` 可能含明文密钥。不要在没有身份认证的情况下向公网开放。开发用 `docker-compose.postgres.yml` 独立使用 PostgreSQL 17 和新卷，默认本机端口 `55432`，只在 `admin` 配置下启用 Adminer。不同主版本不要共用卷。

## 文风控制器安全边界

Style Controller 可解析 TXT、MD、EPUB、PDF、MOBI、AZW3、EQU 参考书，并抽取节奏、句式、对白密度、场景推进、描写比例等抽象文风特征。

安全边界：

- 参考书只用于抽象文风分析。
- 系统不应把长篇原文、专名、桥段或标志性表达写入生成文风配置。
- 解析结果会记录 `parse_mode`、`parse_quality`、`parser_notes`，低置信度解析不会被伪装成高质量样本。

可选解析工具：

```bash
# Debian / Ubuntu
sudo apt update && sudo apt install -y calibre

# macOS
brew install --cask calibre

# 轻量备选
python -m pip install kindleunpack
```

## 与 MiroFish 的关系

FateLoom 是基于 [MiroFish](https://github.com/666ghj/MiroFish) 的叙事世界垂直化衍生与改造项目。

MiroFish 的定位是更宽泛的多 Agent 群体智能预测引擎。FateLoom 将方向收束到虚构世界建模、小说/设定集理解、角色命运推演、剧情发展预测，以及具备连续性约束的长篇生成。

为了与上游许可证保持兼容，本项目采用 GNU Affero General Public License v3.0 开源。详见 [NOTICE](./NOTICE)。

## 开源许可证

FateLoom 采用 GNU Affero General Public License v3.0 开源，详见 [LICENSE](./LICENSE)。
