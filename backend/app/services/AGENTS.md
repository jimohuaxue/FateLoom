# SERVICES MODULE

Core backend engine: simulation orchestration, knowledge graph operations, report generation.

## STRUCTURE

```
services/
├── __init__.py                    # Re-exports all service classes + dataclasses
├── graph_builder.py               # Local graph CRUD
├── ontology_generator.py          # LLM-driven ontology generation
├── oasis_profile_generator.py     # Agent persona generation from local graph entities
├── simulation_manager.py          # Simulation state CRUD + prepare lifecycle
├── simulation_runner.py           # Subprocess mgmt, IPC, action log parsing
├── simulation_config_generator.py # LLM-driven simulation config (time, agents, events)
├── simulation_ipc.py              # File-based IPC client/server for OASIS runners
├── report_agent.py                # ReAct agent: plan → sections → tool calls
├── text_processor.py             # File parsing + text chunking
├── zep_entity_reader.py           # Local graph entity read + filter compatibility layer
├── zep_graph_memory_updater.py    # Post-simulation local graph memory sync
└── zep_tools.py                   # Local graph ReportAgent tool implementations
```

## WHERE TO LOOK

| Task | File | Key Class/Func |
|------|------|---------------|
| Create/manage graph | `graph_builder.py` | `GraphBuilderService` |
| Read/filter entities | `zep_entity_reader.py` | `ZepEntityReader (local compatibility layer)` |
| Generate agent profiles | `oasis_profile_generator.py` | `OasisProfileGenerator` |
| Build simulation config | `simulation_config_generator.py` | `SimulationConfigGenerator` |
| Prepare simulation | `simulation_manager.py` | `SimulationManager.prepare_simulation()` |
| Start/stop simulation | `simulation_runner.py` | `SimulationRunner.start_simulation()` |
| Parse action logs | `simulation_runner.py` | `SimulationRunner._read_action_log()` |
| Agent interview | `simulation_runner.py` | `SimulationRunner.interview_agent()` |
| Generate report | `report_agent.py` | `ReportAgent.generate_report()` |
| Report agent chat | `report_agent.py` | `ReportAgent.chat()` |
| Search graph for report | `zep_tools.py` | `ZepToolsService.search_graph() (local)` |
| InsightForge analysis | `zep_tools.py` | `ZepToolsService.insight_forge()` |
| Panorama overview | `zep_tools.py` | `ZepToolsService.panorama_search()` |
| Interview agents via API | `zep_tools.py` | `ZepToolsService.interview_agents()` |
| IPC with OASIS | `simulation_ipc.py` | `SimulationIPCClient` / `SimulationIPCServer` |
| Sync graph after simulation | `zep_graph_memory_updater.py` | `ZepGraphMemoryUpdater (local compatibility layer)` |

## CONVENTIONS

- All services instantiated per-request (no singleton pattern) — `SimulationManager()`, `ZepEntityReader()`, etc. (`ZepEntityReader` is now a local compatibility layer).
- State persisted as JSON files in `backend/uploads/simulations/<sim_id>/`
- LLM calls go through `LLMClient` wrapper (not raw OpenAI SDK)
- Background work dispatched via `threading.Thread(daemon=True)`, not async

## ANTI-PATTERNS (THIS MODULE)

- **Subprocess spawning**: `SimulationRunner.start_simulation()` launches `backend/scripts/run_*.py` as subprocess — not importable library calls
- **Regex tool parsing**: `ReportAgent._parse_tool_calls()` is a regex fallback for LLM tool calls — both regex and JSON tool calling must be maintained
- **File-based IPC**: `SimulationIPCClient/Server` communicate via JSON files on disk — not sockets
- **Thread-local locale**: Background threads must call `set_locale()` before any `t()` calls