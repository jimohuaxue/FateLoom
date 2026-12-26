# PROJECT KNOWLEDGE BASE

**Generated:** 2026-05-19
**Commit:** fa0f651
**Branch:** main

## OVERVIEW

FateLoom / 织命录 is a multi-agent prediction and novel simulation engine. Upload seed materials → extract entities → build local knowledge graph → generate agent personas (OASIS) → run social simulation → produce prediction report. Stack: Python/Flask backend + Vue 3/Vite frontend, with OpenAI-compatible LLM, local JSON graph memory, and CAMEL-OASIS (social simulation).

## STRUCTURE

```
FateLoom/
├── backend/
│   ├── app/
│   │   ├── api/            # Flask blueprints (graph, simulation, report)
│   │   ├── services/       # Core engine: simulation, graph, report generation
│   │   ├── models/         # Project & Task dataclasses + file persistence
│   │   ├── utils/          # LLM client, file parser, locale, logger, retry
│   │   └── config.py       # Env-based config (LLM_API_KEY, LLM_BASE_URL, etc.)
│   ├── scripts/            # Standalone OASIS simulation runners
│   └── run.py              # Entry point (Flask app factory + dev server)
├── frontend/
│   └── src/
│       ├── api/            # Axios wrapper for backend endpoints
│       ├── components/     # Step-based UI (Step1–Step5)
│       ├── views/          # Page-level components
│       ├── router/         # Vue Router
│       ├── store/          # Reactive state (pendingUpload)
│       └── i18n/           # vue-i18n integration
├── locales/                # en.json, zh.json translation files
├── static/                 # Images, screenshots
├── package.json            # Root orchestrator (npm run dev/setup/build)
├── Dockerfile              # Python+Node hybrid image
└── docker-compose.yml      # Single-service deployment to GHCR
```

## WHERE TO LOOK

| Task | Location | Notes |
|------|----------|-------|
| Add a new API endpoint | `backend/app/api/` | Register blueprint in `__init__.py` |
| Modify simulation logic | `backend/app/services/simulation_*.py` | Runner spawns OASIS scripts as subprocesses |
| Change graph/knowledge ops | `backend/app/services/graph_builder.py`, `zep_entity_reader.py`, `zep_tools.py` | local JSON graph storage/search |
| Add report generation tool | `backend/app/services/report_agent.py` | ReAct agent with tool-calling |
| Add frontend page | `frontend/src/views/` + `router/index.js` | Follow step-component pattern (Step1–Step5) |
| Change locale strings | `locales/en.json`, `locales/zh.json` | Backend locale uses same files via `utils/locale.py` |
| Modify OASIS runner scripts | `backend/scripts/` | Standalone scripts, launched as subprocesses |
| Change LLM provider | `backend/app/config.py` → `.env` | Uses OpenAI SDK format |
| Change Docker build | Root `Dockerfile`, `docker-compose.yml` | Single image, `npm run dev` entrypoint |

## CODE MAP

| Symbol | Type | Location | Role |
|--------|------|----------|------|
| `create_app` | Func | `backend/app/__init__.py` | Flask app factory — registers blueprints, CORS, cleanup |
| `SimulationManager` | Class | `services/simulation_manager.py` | CRUD for simulation state, prepare/start/stop lifecycle |
| `SimulationRunner` | Class | `services/simulation_runner.py` | Subprocess mgmt for OASIS runners, IPC, action logs |
| `ReportAgent` | Class | `services/report_agent.py` | ReAct agent: plan → sections → tool calls |
| `GraphBuilderService` | Class | `services/graph_builder.py` | Local graph CRUD: create, add text, set ontology, get data |
| `ZepToolsService` | Class | `services/zep_tools.py` | Local graph tool impls for ReportAgent (search, InsightForge, Panorama, Interview) |
| `OasisProfileGenerator` | Class | `services/oasis_profile_generator.py` | Generate OASIS agent profiles from local graph entities via LLM |
| `SimulationConfigGenerator` | Class | `services/simulation_config_generator.py` | LLM-driven config generation (time, agents, events, platforms) |
| `LLMClient` | Class | `utils/llm_client.py` | OpenAI-format wrapper: `chat()`, `chat_json()`, auto-cleans thinking tags |
| `Config` | Class | `backend/app/config.py` | Env-based configuration with `validate()` method |

## CONVENTIONS

- **Backend entry**: `backend/run.py` (not `app.py` or `wsgi.py`), invoked via `cd backend && uv run python run.py`
- **Blueprint registration**: Side-effect imports in `backend/app/api/__init__.py` — importing the module registers routes
- **State persistence**: File-based JSON in `backend/uploads/simulations/` — no database
- **Locale**: Backend reads same `locales/` JSON files as frontend; thread-local locale via `set_locale()`/`get_locale()`
- **Config class pattern**: `Config` reads `.env` with `python-dotenv`, validates required keys at startup
- **Frontend**: Vue 3 Composition API (`<script setup>`), no Pinia/Vuex — minimal reactive store
- **Python package manager**: `uv` (not pip/poetry), lock file `backend/uv.lock`
- **No linter/formatter config**: No `.eslintrc`, `ruff.toml`, `mypy.ini`, `.flake8`, `.editorconfig`
- **No test suite**: Only `backend/scripts/test_profile_format.py` (ad hoc script, not `pytest`)

## ANTI-PATTERNS (THIS PROJECT)

- `# noqa: E402, F401` in `backend/app/api/__init__.py` suppresses import-order/unused-import warnings for side-effect blueprint registration — avoid adding more
- Simulation runner spawns OASIS scripts as **subprocesses** (not library calls) — changing spawn args requires touching `SimulationRunner.start_simulation()`
- `SimulationIPCClient/Server` uses **file-based IPC** — not network sockets
- Report agent uses **Regex-based tool call parsing** (`_parse_tool_calls`) as fallback alongside LLM tool calling — both paths must be maintained
- Background tasks use `threading.Thread(daemon=True)` — no task queue, no async framework

## UNIQUE STYLES

- All user-facing strings are i18n'd via `t('key.path')` in backend **and** frontend — key convention: `api.errorName`, `progress.stageName`
- Chinese is the default locale (`zh`), English is secondary
- LLM prompts contain Chinese system instructions; `get_language_instruction()` adapts prompt language to request locale
- OASIS simulation configs are **LLM-generated** per simulation (not static templates)
- "Boost LLM" config (`LLM_BOOST_*` env vars) for faster model on profile generation

## COMMANDS

```bash
# Dev (both frontend + backend)
npm run dev

# Dev individually
npm run backend    # cd backend && uv run python run.py
npm run frontend   # cd frontend && npm run dev

# Install all deps
npm run setup:all

# Docker
docker compose up -d
```

## NOTES

- Ports: Backend `5003`, Frontend `3000`
- Backend reads `.env` from **project root** (`FateLoom/.env`), not `backend/.env`
- `backend/uploads/` is the data directory for simulations, reports, graphs — must be writable
- Docker volume mounts `./backend/uploads:/app/backend/uploads` for persistence
- CI: Tag-push triggers Docker image build to GHCR (`.github/workflows/docker-image.yml`)
- No production WSGI server config — `app.run(threaded=True)` in dev mode only