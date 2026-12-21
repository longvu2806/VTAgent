# Code style & conventions

- Python 3.11+. Built-in generics: `list[str]`, `dict | None`.
- **English only** for code, comments, docstrings and repo docs. Vietnamese appears
  only in runtime strings the end user must see verbatim (e.g. the fixed
  "not found" answer).
- All terminal output via `rich.Console` — never `print()`. Use the shared
  `console` from `observability.py`.
- **Layering — dependencies point inward:** `core/` ← `services/` ← `api/` ← entry points
  (`main.py`, `main_api.py`, `main_worker.py`, `tests/eval/*`). `core/` never imports
  `services/`, `api/` or an entry point; `services/` never imports `api/`. `config.py` and
  `observability.py` are cross-cutting.
- **`core/` and `services/` building blocks are config-free:** they take a `*Config`
  dataclass or plain arguments. The config-aware spots are `core/agent_factory.py` and
  `service_factory.py` (see `configuration_rules.md`).
- **Engine layout:** `core/` groups modules by pipeline stage: `ingestion/` (with `chunkers/`), `retrieval/`,
  `generation/`, `storage/`, `agent/`; `models.py` and `agent_factory.py` stay at its top. Put a new module in the
  stage it belongs to, not at the top of `core/`.
- **Agents** live in `core/agent/<name>/`: `graph.py` (a LangGraph `StateGraph`, nodes are
  methods), `state.py` (TypedDict, types imported at run time), `steps.py` (what nodes
  compute, no model calls), `prompts.py`. Node names differ from state keys.
- **Tenants:** every `services/` query of a tenant's data filters by `tenant_id`, and every
  search goes through `VectorStore.for_tenant`. Test each new route for a second tenant.
- **Lazy-import heavy or optional dependencies** inside the function that needs
  them (e.g. `pdfplumber`, `docx`, `langchain.chat_models`). Type-only imports go
  under `if TYPE_CHECKING:`.
- Run everything from the repository root with absolute imports
  (`from core...`, `from config import settings`) — no packaging.
- Dependencies are pinned with `==` in `requirements.txt`.
