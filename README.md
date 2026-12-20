# Multi-Format Validator

A **Multi-Format Validator** built for **Winter Hacks (Dec 17–20, 2026)** on a local-first AWS open-source stack.

## Problem & Solution
Event organizers, students, and teams publish announcements, schedules, and policies that often contain **stale dates, conflicting rules, or missing details** (like omitting a submission timezone). Multi-Format Validator lets you ingest trusted reference docs (`reference` bucket) and any draft input (`target` bucket), then audits every claim into color-coded **Verified / Conflicts / Missing** cards with citations, a **Route Taken** badge, and a timestamped **Action Trace**.

## Architecture

```mermaid
flowchart LR
    UI["Vite + React + Tailwind (:5173)"] -->|/api/* proxy| SAM["AWS SAM Local (:3000)"]
    SAM --> Health["GET /health"]
    SAM --> Docs["GET /documents"]
    SAM --> Ingest["POST /ingest"]
    SAM --> Run["POST /run"]
    Ingest --> FE["FastEmbed (BAAI/bge-large-en-v1.5)"]
    FE --> OS["OpenSearch 2.19.9 (:9200)<br/>validator-reference & validator-target"]
    Run --> SA["Strands Agents Orchestrator<br/>(OpenAI -> Ollama -> Deterministic)"]
    SA --> OS
    SA --> FC["FireCrawl Web Fallback"]
    SA --> LC["HTTP Link-Rot Probe"]
    SA --> BW["Companion Worker (:8001)<br/>CrewAI + Stagehand + /usr/bin/chromium"]
```

## Key Features & Stack
- **AWS SAM CLI (`template.yaml` + `sam local start-api`)**: Local Python 3.12 Lambda backend across `GET /health`, `GET /documents`, `POST /ingest`, and `POST /run`.
- **OpenSearch (`docker-compose.yml`)**: Local vector store (`2.19.9`) with native k-NN search across two isolated indices (`validator-reference` and `validator-target`).
- **Strands Agents**: Top-level validation orchestrator with real `@tool` definitions (`retrieve_reference_chunks`, `search_web_firecrawl`, `verify_live_page_browser`) and automatic **OpenAI → local Ollama (`qwen3:4b`) → deterministic** fallback.
- **Multi-Format Ingestion (`POST /ingest`)**: Supports `pdf`, `docx` (paragraphs + tables), `text`, `markdown` (heading anchors), `csv`, `json`, and `url` (FireCrawl scrape to Markdown), embedded with **FastEmbed** (`BAAI/bge-large-en-v1.5`).
- **Domain-Aware Gap Checks & Link-Rot Probe (`POST /run`)**: Auto-detects `event`, `schedule`, `policy`, or `general` inputs, checks domain-specific required fields, synthesizes **FireCrawl** fallback evidence, and probes embedded URLs for broken links/redirects.
- **Companion Browser Worker (`worker/`)**: Isolated Python 3.12 service on port `8001` running **CrewAI + Stagehand + Playwright** using native Arch Linux Chromium (`/usr/bin/chromium`).
- **Vite + React + TypeScript + Tailwind UI (`frontend/`)**: 2-column dashboard with live backend health badge, 1-click **Load Golden Fixtures**, OpenSearch-hydrated doc lists, target selector, validation focus dropdown, **Copy Markdown** / **Download JSON** exports, and collapsible **Action Trace**.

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
- **Runtime LLM Provider Switcher:** Select `Auto (OpenAI → Ollama)`, `Ollama (qwen3:4b)`, `Ollama (gemma4:12b)`, `OpenAI only`, or `Deterministic only` per validation run via UI dropdown or `llm_provider` in `POST /run`.
- **Revision Diff & SARIF Export:** Compare consecutive runs (**Diff vs. Previous Run** banner showing resolved/new/unchanged items) and export reports as **Markdown**, **JSON**, or **SARIF 2.1.0**.
- **Drift-Check CLI (`scripts/check_drift.py`):** Re-validates a draft/URL and exits non-zero on findings meeting `--fail-on high|medium|low`. Template workflow in `.github/workflows/drift-check.yml.example`.
- **Containerized Lambda Deploy Artifacts (`deploy/`):** `deploy/Dockerfile.lambda` (pre-baked FastEmbed weights) and `deploy/DEPLOY_AWS.md` for ECR + AWS Lambda + OpenSearch Serverless.

## Quick Start (Single Command)
1. Ensure Docker is running (`sudo systemctl start docker` on Arch/Linux if stopped).
2. Copy `.env.example` to `.env` and add optional `OPENAI_API_KEY` / `FIRECRAWL_API_KEY` (if missing or failing, Multi-Format Validator automatically falls back to local Ollama + deterministic checks).
3. Launch the full stack:
   ```bash
   ./scripts/start_dev.sh
   ```
   Open `http://127.0.0.1:5173`. To stop services later: `./scripts/stop_dev.sh` (or `./scripts/stop_dev.sh --all` to stop OpenSearch too).

### Running Tests
```bash
.venv/bin/pytest tests/ -v -s
cd frontend && npm run build
```

## Third-Party Credits & Licences
| Project / Library | Role | Licence |
| --- | --- | --- |
| [AI Engineering Hub (`patchy631`)](https://github.com/patchy631/ai-engineering-hub) | Reference architecture patterns (`firecrawl-agent`, `web-browsing-agent`) | MIT |
| `strands-agents` | Validation agent orchestration & tool definitions | Apache-2.0 |
| `opensearch` / `opensearch-py` | Two-bucket local k-NN vector store & client | Apache-2.0 |
| `fastembed` | Local ONNX embeddings (`BAAI/bge-large-en-v1.5`) | Apache-2.0 |
| `firecrawl-py` | URL scraping & live web search fallback SDK | MIT |
| `pypdf` | PDF text extraction | BSD-3-Clause |
| `python-docx` | DOCX paragraph & table extraction | MIT |
| `crewai` | Three-agent browser verification pipeline | MIT |
| `stagehand` | Live DOM extraction/action integration | MIT |
| `playwright` | Headless Chromium automation | Apache-2.0 |
| `nest-asyncio` | Nested event loop helper for worker | BSD |
| `ollama` / `openai` | Local & cloud LLM client SDKs | MIT / Apache-2.0 |
| `react`, `vite`, `tailwindcss` | Frontend UI framework & bundler | MIT |
| `lucide-react` | Dashboard icon set | ISC |

## AI Coding Tools Used
- **Antigravity** (Google DeepMind) — initial SAM scaffold, multi-format backend, OpenSearch integration, Chromium worker, Vite/React/Tailwind UI, tests, and documentation.
- **OpenCode** (DeepSeek V4.1 Flash) — planning notes, pivot specs, and template drafting.

## Licence
Licensed under the [MIT License](LICENSE).
