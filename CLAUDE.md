# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install all dependencies (first time)
npm run setup:all

# Run both frontend + backend in dev mode
npm run dev                          # Frontend :3000, backend :5003

# Run individually
npm run backend                      # cd backend && uv run python run.py
npm run frontend                     # cd frontend && npm run dev

# Docker
docker compose up -d

# Run a single backend script
cd backend && uv run python scripts/run_parallel_simulation.py
```

There is no test suite — `backend/scripts/test_profile_format.py` is an ad-hoc script, not pytest.  
There is no linter config (no ruff, eslint, mypy, or editorconfig).

## Architecture

FateLoom / 织命录 is a multi-agent prediction and novel simulation engine. The workflow:  
**Upload files → extract entities → build local knowledge graph → generate OASIS agent personas → run social simulation → generate prediction report → interact with agents**

### Stack
- **Backend**: Python 3.11, Flask, `uv` package manager, OpenAI-compatible LLM API, local JSON graph memory, CAMEL-OASIS (social simulation via subprocess)
- **Frontend**: Vue 3 + Vite, Vue Router, vue-i18n, Axios
- **Config**: `.env` in project root (not `backend/.env`) — `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL_NAME`; only LLM settings are required for runtime

### Backend structure (`backend/`)

| Path | Role |
|------|------|
| `run.py` | Entry point — validates config, calls `create_app()`, runs on `:5003` |
| `app/__init__.py` | Flask app factory — registers 4 blueprints (`graph`, `simulation`, `report`, `novel`), CORS, logging middleware |
| `app/config.py` | `Config` class — reads project-root `.env`, `validate()` called at startup |
| `app/api/` | Flask blueprints; routes registered via side-effect imports in `api/__init__.py` |
| `app/services/` | Core engine (see below) |
| `app/models/` | `Project`, `Task`, `NovelProject`, `Chapter` dataclasses with JSON persistence |
| `app/utils/` | `LLMClient`, `FileParser`, `locale`, `logger`, `retry` |
| `backend/scripts/` | Standalone OASIS simulation runners — launched as subprocesses, not imported |
| `backend/uploads/` | Runtime data: simulation state JSON files, novel chapters, project metadata — must be writable |

**Key service classes:**

| Class | File | Role |
|-------|------|------|
| `GraphBuilderService` | `services/graph_builder.py` | Local JSON graph CRUD |
| `OasisProfileGenerator` | `services/oasis_profile_generator.py` | Generate OASIS agent profiles from local graph entities via LLM |
| `SimulationManager` | `services/simulation_manager.py` | Simulation state CRUD, prepare/start/stop lifecycle |
| `SimulationRunner` | `services/simulation_runner.py` | Subprocess management for OASIS runners, file-based IPC, action log parsing |
| `ReportAgent` | `services/report_agent.py` | ReAct agent: plan → sections → tool calls |
| `ZepToolsService` | `services/zep_tools.py` | Local graph tool implementations for ReportAgent (search, InsightForge, Panorama, Interview) |
| `LLMClient` | `utils/llm_client.py` | OpenAI-format wrapper with `chat()` / `chat_json()`, strips thinking tags |

### Frontend structure (`frontend/src/`)

- `api/` — Axios wrappers per blueprint; base URL defaults to same-origin `/api`; dev proxy forwards to backend `:5003`
- `components/` — Step-based workflow components (`Step1GraphBuild.vue` through `Step5Interaction.vue`)
- `views/` — Page-level route components (`MainView`, `SimulationView`, `ReportView`, `InteractionView`, plus Novel* variants)
- `router/index.js` — 10 routes using `projectId`/`simulationId`/`reportId` params
- `store/pendingUpload.js` — Minimal reactive state (no Pinia/Vuex); don't add a state management library
- `i18n/index.js` — Loads from `/locales/*.json`, locale saved to localStorage

### Localization

`locales/en.json` and `locales/zh.json` are **shared** between frontend and backend. Chinese is the default locale (`zh`). Key naming convention: `api.errorName`, `progress.stageName`. All user-facing strings must be added to both files.

Backend uses thread-local locale via `set_locale()`/`get_locale()` in `utils/locale.py` — background threads must call `set_locale()` before any `t()` calls.

## Critical patterns

**Blueprint registration**: Routes register via side-effect imports in `backend/app/api/__init__.py`. The `# noqa: E402, F401` comments are intentional — don't remove them.

**Subprocess simulation**: `SimulationRunner.start_simulation()` launches `backend/scripts/run_*.py` as a subprocess. OASIS is not called as a library. Changing runner behavior requires modifying both the runner scripts and the subprocess spawn args.

**File-based IPC**: `SimulationIPCClient`/`SimulationIPCServer` communicate via JSON files on disk (not sockets). This is intentional for the subprocess architecture.

**Dual tool-call parsing**: `ReportAgent._parse_tool_calls()` uses regex as a fallback alongside LLM tool calling. Both paths must be maintained.

**State persistence**: No database — simulation state is JSON files in `backend/uploads/simulations/<sim_id>/`.

**Background tasks**: `threading.Thread(daemon=True)` — no task queue, no async framework. Don't introduce Celery/RQ without a clear need.

**LLM calls**: Always go through `LLMClient`, never raw OpenAI SDK. A "Boost LLM" config (`LLM_BOOST_*` env vars) enables a faster model for profile generation.

**No production server**: The app uses Flask's dev server (`app.run(threaded=True)`). There is no WSGI/gunicorn config.

## Where to make changes

| Task | Location |
|------|----------|
| Add API endpoint | `backend/app/api/` + register in `api/__init__.py` |
| Modify simulation logic | `backend/app/services/simulation_*.py` |
| Change graph/knowledge ops | `services/graph_builder.py`, `zep_entity_reader.py`, `zep_tools.py` |
| Add report tool | `services/report_agent.py` + `services/zep_tools.py` |
| Add frontend page | `frontend/src/views/` + `router/index.js` |
| Change locale string | `locales/en.json` + `locales/zh.json` (both required) |
| Modify OASIS runner | `backend/scripts/run_*.py` (standalone, not imported) |
| Change LLM provider | `backend/app/config.py` → `.env` |
