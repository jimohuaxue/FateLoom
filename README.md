<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./static/image/fateloom-logo-dark.svg" />
    <img src="./static/image/fateloom-logo.svg" alt="FateLoom / 织命录" width="560" />
  </picture>
</p>

<h1 align="center">FateLoom / 织命录</h1>

<p align="center">
  <strong>A narrative simulation engine for fictional worlds.</strong>
  <br />
  Turn stories into knowledge graphs, agents, simulations, and fate reports.
</p>

<p align="center">
  <a href="./README-ZH.md">中文</a>
  ·
  <a href="#quick-start">Quick Start</a>
  ·
  <a href="https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe"><strong>Download for Windows</strong></a>
  ·
  <a href="https://github.com/jimohuaxue/FateLoom/releases/latest">All downloads</a>
  ·
  <a href="./TODO.md">Roadmap (中文)</a>
  ·
  <a href="./NOTICE">Attribution</a>
</p>

<p align="center">
  <img alt="License" src="https://img.shields.io/badge/license-AGPL--3.0--only-black?style=for-the-badge" />
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-111827?style=for-the-badge&logo=python" />
  <img alt="Vue" src="https://img.shields.io/badge/Vue-3-111827?style=for-the-badge&logo=vuedotjs" />
  <img alt="Flask" src="https://img.shields.io/badge/Flask-API-111827?style=for-the-badge&logo=flask" />
</p>

---

## What Is FateLoom?

FateLoom is an open-source engine for **fictional world modeling, character fate simulation, and story development forecasting**.

It takes seed materials such as novels, lore documents, character notes, outlines, or worldbuilding drafts, then turns them into a local knowledge graph. From that graph, it generates autonomous character agents, runs multi-agent social simulations, and produces structured prediction reports or long-form chapters.

```text
Seed materials
  -> Local knowledge graph
  -> Character agents
  -> Multi-agent simulation
  -> Fate prediction report
```

FateLoom is built for creators, researchers, and tool builders who want to ask:

- What may happen next in this fictional world?
- How would each character react to a new event, conflict, or constraint?
- Which relationships and hidden forces are shaping the next state of the story?
- How can a long-form novel preserve continuity across characters, timelines, rules, and style?

## Highlights

| Layer | What FateLoom Does |
| --- | --- |
| World Memory | Builds a local JSON-backed knowledge graph from uploaded seed materials. |
| Agent Design | Generates graph-grounded personas, roles, motivations, and behavior tendencies. |
| Simulation | Runs CAMEL-OASIS social simulations with the optional simulation extra. |
| Reporting | Produces graph-backed prediction reports with structured reasoning. |
| Novel Flow | Supports character cards, narrative config, chapter generation, checkpoint, and rollback. |
| Style Control | Extracts abstract writing-style features from reference books without copying source text. |

## Editing and story continuity

- Compare a [selection rewrite](docs/SELECTION-REWRITE.md) paragraph by paragraph. Apply only checked changes and undo before further edits. Exports read the saved manuscript.
- Review [character memories and plot threads](docs/CONTINUITY.md) against quoted lines before accepting suggestions. [Earlier passages](docs/PASSAGE-RECALL.md) can be retrieved locally for planning and drafting, with a configurable character budget.
- Choose [models and rates](docs/CHAPTER-USAGE.md) by book and stage. Track token counts, retries and missing usage. The desktop stores new keys in [Windows Credential Manager](docs/MODEL_KEYS.md). Servers can load read-only secret files.

## Resume a manuscript

Search the novel library by title, genre, premise or theme. Open an existing chapter from the chapter list, or export saved prose as TXT or Markdown. During regeneration, exports use the last saved text. They omit working drafts and chapters with no saved prose.

In chapter review, wait for **Draft saved** before leaving. Reopen to preview, restore or discard the recovery copy. **Ctrl+S / Cmd+S** commits it to the chapter and preserves the previous version. If another window has edited the same chapter, copy your work before reloading. Drafts live on the backend with your project; back up the `uploads` directory separately.

Opening an interrupted project checks existing tasks rather than starting another model call. Retry restarts the affected stage and may incur charges. Chapter regeneration keeps the saved text until a replacement succeeds. Next-chapter recommendations are opt-in.

## Product Modes

### Fate Prediction

Use this mode when you want to explore possible story futures.

```text
seed materials
  -> ontology
  -> graph
  -> personas
  -> simulation config
  -> social simulation
  -> prediction report
  -> report / agent interaction
```

### Long-Form Creation

Use this mode when you want to generate chapters while keeping continuity visible.

```text
world / character / outline materials
  -> story graph
  -> character cards
  -> human review
  -> narrative configuration
  -> chapter generation
  -> review / checkpoint / rollback
```

## Screens And Brand

- Bilingual logo: [light backgrounds](./static/image/fateloom-logo.svg) · [dark backgrounds](./static/image/fateloom-logo-dark.svg). Both wordmarks are outlined, so no fonts are required.
- Standalone emblem: [light backgrounds](./frontend/src/assets/logo/fateloom-hero.svg) · [dark backgrounds](./frontend/src/assets/logo/fateloom-hero-dark.svg).
- [App icon](./frontend/public/fateloom-icon.svg) · [Simplified favicon](./frontend/public/favicon.svg) for 16–48 px. PNG and ICO exports are included for desktop and mobile.

## Architecture

```text
FateLoom
├─ backend/        Python / Flask API, graph, simulation, report, novel services
├─ frontend/       Vue 3 / Vite interface
├─ locales/        Shared zh/en locale files
├─ static/image/   Brand assets for README and public docs
├─ scripts/        Utility scripts
└─ installer/      Windows installer definition
```

Core stack:

- Backend: Python, Flask, OpenAI-compatible LLM client
- Frontend: Vue 3, Vite, vue-i18n, D3
- Memory: local JSON graph storage by default
- Simulation: CAMEL-OASIS runners
- Packaging: Docker, Electron, Inno Setup

## Quick Start

### Requirements

- Node.js 20.19+ or 22.12+
- Python 3.11 or 3.12
- uv
- An OpenAI-compatible LLM API key

### Install

```bash
npm run setup:all
```

The default writing edition supports import, graphs, characters, drafting, reviews, plot branches and export without CAMEL, OASIS or PyTorch. To simulate social platforms, also run `npm run setup:simulation` before `npm run dev`. For Python-only installs use `uv sync --locked --extra simulation` in `backend/` or install `requirements-simulation.txt`. Stop the service before switching back with `uv sync --locked`. Docker still includes simulation.

New desktop libraries use SQLite. Existing file libraries remain in their original format. Library search covers characters, chapter titles, saved prose and timeline events. Unsaved recovery drafts are excluded. Keep `uploads/fateloom.sqlite3` with its attachments and hidden identity file. See [backup, migration and rollback](docs/BACKUP.md).

### Configure

```bash
cp .env.example .env
```

Edit `.env`:

```env
LLM_API_KEY=your_api_key_here
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL_NAME=qwen-plus

FLASK_PORT=5003
SECRET_KEY=change-me-to-a-random-secret

# New libraries use SQLite. The separate timeline is for legacy file mode only.
FATELOOM_STORAGE=auto
TIMELINE_DATABASE_URL=none
```

### Run

```bash
npm run dev
```

Default URLs:

- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:5003`

## Commands

```bash
npm run frontend             # frontend only
npm run backend              # backend only
npm run build                # frontend production build
npm run setup:backend        # sync backend dependencies
npm run style:parser:check   # check reference-book parser capabilities
```

## Windows EXE / Installer

**[Download the Writing installer for Windows x64](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe)**. No GitHub account, Python, Node.js or database installation required.

| Choose one edition | Installer | Portable |
| --- | --- | --- |
| Writing · drafting, review, knowledge graphs and plot branches | [Download EXE](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Setup.exe) | [Download ZIP](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Writing-Windows-x64-Portable.zip) |
| Full · also includes social simulation dependencies | [Download EXE](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Full-Windows-x64-Setup.exe) | [Download ZIP](https://github.com/jimohuaxue/FateLoom/releases/latest/download/FateLoom-Full-Windows-x64-Portable.zip) |

Run the installer or extract the entire ZIP and launch `FateLoom.exe`. Both editions use Electron on Windows 10/11 x64. Configure your own model provider in Settings. Usage fees may apply. The editions share a library; avoid concurrent edits and [back up](docs/BACKUP.md) before upgrading.

Unsigned builds may trigger an unknown-publisher warning. Use the [official release](https://github.com/jimohuaxue/FateLoom/releases/latest) and verify [SHA-256](https://github.com/jimohuaxue/FateLoom/releases/latest/download/SHA256SUMS.txt). [Build and release instructions](WINDOWS-DESKTOP.md).

## PostgreSQL server

For a new installation copy `.env.docker.example` to `.env` and set unique `POSTGRES_PASSWORD` and `SECRET_KEY` values. Preserve existing configuration. The default image includes simulation. Set `FATELOOM_EDITION=writing` for a writing-only server. [Back up and migrate existing libraries](docs/BACKUP.md) first, including reconciling any external legacy timeline.

```sh
docker compose up -d --build --wait
curl http://127.0.0.1:3000/api/system/ready
```

Open `http://127.0.0.1:3000`. A single Waitress process serves the UI and API. PostgreSQL 16 stays on the internal network. Keep the database, `FATELOOM_UPLOADS_PATH` (default `./backend/uploads`) and `server_settings` volume private. The latter can contain plaintext keys. Require authentication before exposing the app externally. For development, `docker-compose.postgres.yml` uses PostgreSQL 17 with its own volume and loopback port `55432`. Adminer requires the `admin` profile. Never share a data volume across major versions.

## Style Controller Safety

The Style Controller can parse TXT, MD, EPUB, PDF, MOBI, AZW3, and EQU reference books. It extracts abstract writing-style signals such as rhythm, sentence shape, dialogue density, pacing, and descriptive balance.

Safety boundary:

- Reference books are used for abstract style analysis.
- The system should not copy long passages, named entities, plot beats, or distinctive expressions from reference works into generated style settings.
- Parser output records `parse_mode`, `parse_quality`, and `parser_notes` so low-confidence parsing stays visible.

Optional parser tools:

```bash
# Debian / Ubuntu
sudo apt update && sudo apt install -y calibre

# macOS
brew install --cask calibre

# Lightweight fallback
python -m pip install kindleunpack
```

## Relationship To MiroFish

FateLoom is a narrative-world focused derivative and adaptation of [MiroFish](https://github.com/666ghj/MiroFish), a multi-agent swarm intelligence prediction engine.

MiroFish aims at broad prediction scenarios. FateLoom narrows the direction toward fictional world modeling, novel/lore understanding, character fate simulation, plot development forecasting, and continuity-aware long-form generation.

The project is released under the GNU Affero General Public License v3.0 to preserve compatibility with the upstream license. See [NOTICE](./NOTICE).

## License

FateLoom is licensed under the GNU Affero General Public License v3.0. See [LICENSE](./LICENSE).
