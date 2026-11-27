# OpenPipe

**Local-first AI workspace for data pipelines created, operated, and self-healed by persistent AI agents.**

Inspired by [OpenBot](https://open.bot/)'s persistent local-first teammate architecture, **OpenPipe** treats every data pipeline as an autonomous, AI-owned workspace backed by **Python**, **dlt**, and **DuckDB**.

---

## Screenshots

### Autonomous Self-Healing & Persistent Pipeline Chat
Each pipeline has a dedicated AI maintainer with persistent memory. When upstream schema drift breaks a run, the agent diagnoses the error, patches the SQL/Python code, logs the incident to `memory.md`, and re-runs to verify.

![Agent Chat and Self-Healing Diff](docs/screenshots/agent-chat-self-heal.png)

### Live Code & Memory Workspace
Inspect and edit `extract_load.py`, `transform.sql`, `memory.md`, and `pipeline.yaml` directly from the workspace.

![Code and Memory Editor](docs/screenshots/code-and-memory.png)

### Built-in DuckDB Explorer
Browse materialized `raw` and `analytics` tables, run ad-hoc SQL queries, and publish datasets to `Shared/Transfers/` with one click.

![DuckDB Explorer](docs/screenshots/duckdb-explorer.png)

### Auditable Shared Transfers (SHA-256 Verified)
Cross-pipeline data handoffs are exported as Parquet or CSV into `~/OpenPipe/Shared/Transfers/` alongside an automatic `.openpipe-transfer.json` manifest with cryptographic SHA-256 verification.

![Auditable Shared Transfers](docs/screenshots/shared-transfers.png)

---

## Architecture

Every pipeline lives locally on disk under `~/OpenPipe` (configurable via `OPENPIPE_HOME`):

```text
~/OpenPipe/
├── Pipelines/
│   └── <pipeline-id>/
│       ├── pipeline.yaml        # Manifest: schedule, model/provider, auto-heal policy
│       ├── extract_load.py      # AI-generated Python / dlt ingestion code
│       ├── transform.sql        # AI-maintained DuckDB SQL transformation layer
│       ├── memory.md            # Persistent agent memory of schema quirks & healing incidents
│       ├── warehouse.duckdb     # Local DuckDB analytics warehouse
│       └── runs/<run-id>.json   # Execution logs, row counts, and schema snapshots
├── Shared/
│   └── Transfers/               # Parquet/CSV dataset handoffs + .openpipe-transfer.json (SHA-256)
├── audit.jsonl                  # Append-only governance & tool-execution audit log
├── settings.json                # Local BYOK API keys, Ollama URL, & approval policies
└── state.db                     # Local SQLite metadata store
```

## Key Capabilities

- **Persistent AI Pipeline Maintainers**: Create pipelines from natural language, chat with each pipeline's dedicated agent, and preserve schema/incident memory in `memory.md`.
- **Python-Native Local Stack**: Runs real `dlt` ingestion and `DuckDB` SQL transformations with an interactive DuckDB Explorer built into the web UI.
- **Autonomous Self-Healing + Drift Simulation**: Click **Simulate Drift** to inject a realistic upstream column rename, watch the DuckDB run fail, and trigger **AI Auto-Heal** to diagnose, patch, update `memory.md`, and re-verify.
- **Model-Agnostic BYOK & Coding CLI Adapters**:
  - **API Providers (BYOK)**: Anthropic Claude, OpenAI, Google Gemini
  - **Local Models**: Ollama (`http://localhost:11434`)
  - **Coding CLI Adapters**: Claude Code (`claude -p`), Codex (`codex exec`)
  - **Built-in Local Engine**: Zero-config offline fallback so you can test the full create/run/drift/heal loop without API keys.
- **Auditable Shared Transfers**: Export any DuckDB table to `~/OpenPipe/Shared/Transfers/` as Parquet or CSV with an automatic `.openpipe-transfer.json` manifest and **SHA-256 checksum**.
- **Governance & Approval Gates**: Configure pipelines as `auto`, `require_approval`, or `disabled` for self-healing patches, with an **Approvals** queue, destructive SQL guards, and append-only `audit.jsonl`.

---

## Quick Start

### Prerequisites
- Python 3.11+
- Node.js 20+ (for building or developing the web UI)

### 1. Setup

```bash
git clone https://github.com/CedricLeong/openpipe.git
cd openpipe

# Backend virtual environment
python3 -m venv backend/.venv
backend/.venv/bin/pip install -e "backend[dev]"

# Build Web Workspace
cd web && npm install && npm run build && cd ..
```

### 2. Initialize workspace & seed a starter pipeline

```bash
make init
```

### 3. Start OpenPipe (Backend API + Web Workspace)

```bash
make serve
# Open http://127.0.0.1:8420
```

For frontend hot-reload development, run both in separate terminals:

```bash
# Terminal 1 — FastAPI backend on :8420
make serve

# Terminal 2 — Vite React UI on :5173 (proxied to :8420)
make dev-web
```

---

## CLI Reference

```bash
openpipe init                                     # Initialize ~/OpenPipe and seed starter pipeline
openpipe serve --host 127.0.0.1 --port 8420       # Start local API + Web Workspace
openpipe create "Ingest GitHub repo stars..."     # Create a new AI-maintained pipeline
openpipe list                                     # List all pipelines, health, rows, and tables
openpipe run <pipeline-id>                        # Execute extract_load.py + transform.sql
openpipe heal <pipeline-id>                       # Diagnose & self-heal latest failure
openpipe status                                   # Show workspace summary & pending approvals
```

## REST API Overview

| Endpoint | Description |
| --- | --- |
| `GET /api/health` | Workspace status, pipeline count, pending approvals |
| `GET /api/providers` | Available BYOK APIs, Ollama, and local coding CLIs |
| `GET / POST /api/pipelines` | List or create AI-maintained pipelines |
| `POST /api/pipelines/{id}/run` | Execute `extract_load.py` and `transform.sql` |
| `POST /api/pipelines/{id}/simulate-drift` | Inject realistic upstream schema drift |
| `POST /api/pipelines/{id}/heal` | Diagnose failure, apply/queue fix, and re-verify |
| `POST /api/pipelines/{id}/chat` | Chat with the pipeline's persistent AI maintainer |
| `GET / PUT /api/pipelines/{id}/files` | Inspect and edit workspace code & `memory.md` |
| `GET /api/pipelines/{id}/tables` | Introspect DuckDB warehouse schemas |
| `POST /api/pipelines/{id}/query` | Run read-only SQL queries against DuckDB |
| `GET / POST /api/transfers` | List or publish SHA-256 verified Shared Transfers |
| `GET /api/approvals` | List governance approval requests (`approve` / `reject`) |
| `GET /api/audit` | Read append-only `audit.jsonl` governance events |

---

## Testing

```bash
make test
```

Runs end-to-end tests covering real `dlt` + `DuckDB` execution, SQL querying, SHA-256 Parquet Shared Transfers, simulated upstream schema drift, autonomous self-healing, `memory.md` persistence, governance approval gates, and audit logging.

## License

MIT
