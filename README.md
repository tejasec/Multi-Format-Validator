# Multi-Format Validator

A **Multi-Format Input Validator & Gap/Fact-Checker** built for **Winter Hacks (Dec 17–20, 2026)** on a local-first AWS open-source stack.

## Problem & Solution
Event organizers, students, and teams publish announcements, schedules, and policies that often contain **stale dates, conflicting rules, or missing details** (like omitting a submission timezone, or claiming a live demo call when judging is video-only). Multi-Format Validator lets you ingest trusted reference docs (`reference` bucket) and any draft input (`target` bucket), then audits every claim into color-coded **Verified / Conflicts / Missing** cards with clickable citations, a **Route Taken** badge (`Local Docs` | `FireCrawl Web Fallback` | `Stagehand Browser Action`), and a timestamped **Action Trace**.

## Architecture

```mermaid
flowchart LR
    UI["Vite + React + Tailwind (:5173)"] -->|/api/* proxy| SAM["AWS SAM Local (:3000)"]
    SAM --> Health["GET /health"]
    SAM --> Docs["GET /documents"]
    SAM --> Ingest["POST /ingest"]
    SAM --> Run["POST /run"]
    SAM --> Memory["GET /memory"]
    SAM --> Reports["GET /reports"]
    Ingest --> FE["FastEmbed (BAAI/bge-large-en-v1.5)"]
    FE --> OS["OpenSearch 2 (:9200)<br/>validator-reference, validator-target, validator-memory"]
    Run --> SA["Strands Agents Orchestrator<br/>(Deterministic default / OpenAI -> Ollama -> Deterministic)"]
    SA --> OS
    SA --> FC["FireCrawl Web Fallback"]
    SA --> LC["HTTP Link-Rot Probe"]
    SA --> BW["Companion Worker (:8001)<br/>CrewAI + Stagehand + /usr/bin/chromium"]
    Ingest -.->|opt-in| LS["LocalStack (:4566)<br/>S3 + DynamoDB"]
    Reports -.->|opt-in| LS
```

## Key Features & Stack
- **AWS SAM CLI (`template.yaml` + `sam local start-api`)**: Local Python 3.12 Lambda backend with **6 functions**: `HealthFunction` (`GET /health`), `DocumentsFunction` (`GET /documents`), `IngestFunction` (`POST /ingest`), `RunFunction` (`POST /run`), `MemoryFunction` (`GET /memory`), and `ReportsFunction` (`GET /reports`), running via Docker.
- **OpenSearch (`docker-compose.yml`)**: Local vector store (`opensearchproject/opensearch:2`) with native k-NN search across isolated indices (`validator-reference`, `validator-target`, and `validator-memory`).
- **Strands Agents**: Top-level validation orchestrator with real `@tool` definitions (`retrieve_reference_chunks`, `search_web_firecrawl`, `verify_live_page_browser`) and automatic **OpenAI → local Ollama (`qwen3:4b`) → deterministic** fallback (UI defaults to **Deterministic only** for fast, timeout-free local runs).
- **Multi-Format Ingestion (`POST /ingest`)**: Supports `pdf`, `docx` (paragraphs + tables), `text`, `markdown` (heading anchors), `csv`, `json`, and `url` (FireCrawl scrape to Markdown), embedded with **FastEmbed** (`BAAI/bge-large-en-v1.5`, 1024-dim).
- **Domain-Aware Gap Checks & Link-Rot Probe (`POST /run`)**: Auto-detects `event`, `schedule`, `policy`, or `general` inputs, checks domain-specific required fields, synthesizes **FireCrawl** fallback evidence, and probes embedded URLs for broken links/redirects.
- **Companion Browser Worker (`worker/`)**: Isolated Python 3.12 service on port `8001` running **CrewAI + Stagehand + Playwright** (Planner → Browser Automation → Synthesis) using native Chromium (`/usr/bin/chromium`).
- **Vite + React + TypeScript + Tailwind UI (`frontend/`)**: 2-column dashboard with live backend health badge, 1-click **Load Golden Fixtures**, OpenSearch-hydrated doc lists, target selector, validation focus dropdown, runtime LLM provider switcher, **History** drawer, **Markdown / JSON / SARIF 2.1.0** exports, and collapsible **Action Trace**.

## Implemented Extras
- **LocalStack S3 + DynamoDB Persistence (opt-in):** Run `docker compose --profile localstack up -d` and set `LOCALSTACK_URL=http://localhost:4566` (or pass `--parameter-overrides LocalstackUrl=http://host.docker.internal:4566` to SAM). Raw inputs archive to S3 (`multi-format-validator-inputs`) and reports persist to DynamoDB (`multi-format-validator-reports`), browsable via **`GET /reports`** and the UI **History** drawer.
- **Persistent Entity Memory (`GET /memory`):** Stores recurring verified entities (date windows, timezones, reachable URLs) in OpenSearch (`validator-memory`) and recalls them on subsequent audits.
- **MCP Server Wrapper (`mcp_server.py`):** Exposes `health_check`, `list_documents`, `ingest_document`, `validate_input`, `list_reports`, and `list_memory_entities` over stdio (`mcp 2.x` `MCPServer`). Register in Cursor/Claude Desktop/Antigravity:
  ```json
  {
    "mcpServers": {
      "multi-format-validator": {
        "command": "/path/to/Multi-Format-Validator/.venv/bin/python",
        "args": ["/path/to/Multi-Format-Validator/mcp_server.py"],
        "env": { "MULTI_FORMAT_VALIDATOR_API_URL": "http://127.0.0.1:3000" }
      }
    }
  }
  ```
- **Runtime LLM Provider Switcher:** UI defaults to **`Deterministic only`** (`llm_provider: "deterministic"`) for reliable local runs; you can also select `Auto (OpenAI → Ollama)`, `Ollama (qwen3:4b)`, `Ollama (gemma4:12b)`, or `OpenAI only` per validation run via UI dropdown or `llm_provider` in `POST /run`.
- **Revision Diff & SARIF Export:** Compare consecutive runs (**Diff vs. Previous Run** banner showing resolved/new/unchanged items) and export reports as **Markdown**, **JSON**, or **SARIF 2.1.0**.
- **Drift-Check CLI (`scripts/check_drift.py`):** Re-validates a draft/URL and exits non-zero on findings meeting `--fail-on high|medium|low`. Template workflow in `.github/workflows/drift-check.yml.example`.
- **Containerized Lambda Deploy Artifacts (`deploy/`):** `deploy/Dockerfile.lambda` (pre-baked FastEmbed weights) and `deploy/DEPLOY_AWS.md` for ECR + AWS Lambda + OpenSearch Serverless.

## Quick Start (Single Command — Linux / macOS)
1. Ensure Docker is running (`sudo systemctl start docker` on Linux if stopped).
2. Copy `.env.example` to `.env` and add optional `OPENAI_API_KEY` / `FIRECRAWL_API_KEY` (if missing or failing, Multi-Format Validator automatically falls back to local Ollama + deterministic checks).
3. Launch the full stack:
   ```bash
   ./scripts/start_dev.sh
   ```
   Open `http://127.0.0.1:5173`. To stop services later: `./scripts/stop_dev.sh` (or `./scripts/stop_dev.sh --all` to stop OpenSearch too).

## Quick Start (Windows)
1. Install and start **Docker Desktop** (with WSL 2 backend enabled).
2. Copy `.env.example` to `.env` in PowerShell (optional `OPENAI_API_KEY` / `FIRECRAWL_API_KEY`):
   ```powershell
   Copy-Item .env.example .env
   ```
3. **Option A — WSL 2 / Git Bash (recommended):** Run the same launcher script from inside the repo:
   ```bash
   ./scripts/start_dev.sh
   ```
4. **Option B — Native PowerShell:**
   ```powershell
   # 1. Start OpenSearch
   docker compose up -d

   # 2. Build Lambda artifacts (first run or after src/ changes)
   sam build --use-container

   # 3. Backend API (new PowerShell window)
   sam local start-api --port 3000 --add-host host.docker.internal:host-gateway --warm-containers LAZY

   # 4. Frontend UI (new PowerShell window)
   cd frontend
   npm install
   npm run dev
   ```
   *(Optional)* For the companion browser worker, create/activate a Python 3.12 venv and run `worker/` on port `8001` (with Playwright Chromium installed via `python -m playwright install chromium`).
5. Open `http://127.0.0.1:5173`. To stop OpenSearch: `docker compose down`.

### Running Tests
```bash
# Linux / macOS
.venv/bin/pytest tests/ -v -s

# Windows (PowerShell)
.venv\Scripts\pytest tests/ -v -s

cd frontend && npm run build
```

## Third-Party Credits & Licences
| Project / Library | Source | Role | Licence |
| --- | --- | --- | --- |
| **patchy631/ai-engineering-hub** — *FireCrawl Agent* & *Web Browsing Agent* | https://github.com/patchy631/ai-engineering-hub | Reference architecture patterns (Corrective RAG + 3-agent CrewAI/Stagehand) | MIT |
| `strands-agents` | https://github.com/strands-agents/sdk-python | Validation agent orchestration & `@tool` definitions | Apache-2.0 |
| `opensearch` / `opensearch-py` | https://github.com/opensearch-project/OpenSearch | Two-bucket local k-NN vector store & entity memory index | Apache-2.0 |
| `fastembed` | https://github.com/qdrant/fastembed | Local ONNX embeddings (`BAAI/bge-large-en-v1.5`) | Apache-2.0 |
| `firecrawl-py` | https://github.com/firecrawl/firecrawl | URL scraping & live web search fallback SDK | MIT |
| `pypdf` / `python-docx` | PyPI | PDF text extraction & DOCX paragraph/table extraction | BSD-3-Clause / MIT |
| `crewai` | https://github.com/crewAIInc/crewAI | Three-agent browser verification pipeline (Planner → Browser Automation → Synthesis) | MIT |
| `stagehand` | https://github.com/browserbase/stagehand | Live DOM extraction/action integration | MIT |
| `playwright` | https://github.com/microsoft/playwright-python | Headless native Chromium automation (`/usr/bin/chromium`) | Apache-2.0 |
| `mcp` | https://github.com/modelcontextprotocol/python-sdk | Stdio MCP server wrapper (`mcp_server.py`, `mcp 2.x` `MCPServer`) | MIT |
| `ollama` / `openai` / `nest-asyncio` | PyPI | Local & cloud LLM client SDKs & async worker helper | MIT / Apache-2.0 / BSD |
| `react`, `vite`, `tailwindcss`, `lucide-react` | npm | 2-column validation dashboard UI & icon set | MIT / ISC |

## AI Coding Tools Used
- `2026-12-17` — **Antigravity** (Google DeepMind) — initial SAM CLI scaffold, starter Lambda handlers, Playwright Arch setup check, and README.
- `2026-12-18` — **OpenCode** (DeepSeek V4.1 Flash via opencode) — project planning docs, pivot specs, and template drafting/editing.
- `2026-12-18` — **Antigravity** (Google DeepMind) — multi-format ingestion (`src/ingest.py`), `BAAI/bge-large-en-v1.5` + OpenSearch two-bucket indexing, Strands pipeline (`src/run.py`), Chromium worker (`worker/`), golden tests, and Vite + React + Tailwind dashboard (`frontend/`).
- `2026-12-19` — **Antigravity** (Google DeepMind) — `GET /documents`, OpenAI → Ollama → deterministic fallback chain, Strands `@tool` loop, FireCrawl evidence synthesis, domain-aware checks, link-rot probe, `scripts/start_dev.sh`, `ROADMAP_EXTRAS.md`, frontend hydration/export polish, and credits/README completion.
- `2026-12-20` — **Antigravity** (Google DeepMind) — Windows Quick Start, `start_dev.sh` fixes (OpenSearch container reuse, `.aws-sam/build/template.yaml` guard, FastEmbed pre-caching & `model*.onnx` check), UI default to `deterministic` with double-click guard, and README/writeup alignment.

## Licence
Licensed under the [MIT License](LICENSE).
