# WebAuto — Multi-Format Input Validator & Gap/Fact-Checker

A **Multi-Format Input Validator & Gap/Fact-Checker** built for **Winter Hacks (Dec 17–20, 2026)** on a local-first AWS open-source stack.

## Problem & Solution
Event organizers, students, and teams upload trusted reference docs (`reference` bucket) and a draft announcement, schedule, or document to check (`target` bucket). WebAuto:
1. **Multi-format ingestion (`POST /ingest`)**: Parses `pdf`, `docx`, `text`, `markdown`, `csv`, `json`, and `url` (via FireCrawl), embeds chunks with **FastEmbed** (`BAAI/bge-large-en-v1.5`), and indexes them into two separate **OpenSearch** indices (`validator-reference` and `validator-target`).
2. **4-stage validation (`POST /run`)**: Orchestrated by **Strands Agents** — extracts structured claims/fields, cross-checks against the `reference` OpenSearch bucket with relevance filtering, falls back to **FireCrawl** web search for uncovered claims, and optionally dispatches a **CrewAI + Stagehand + Playwright** companion worker (`worker/stagehand_worker.py`) using Arch Linux native Chromium (`/usr/bin/chromium`) for dynamic URLs.
3. **Structured JSON report**: Returns `verified`, `conflicts_or_outdated` (with `severity` and `explanation`), `lacking_or_missing` (with `severity` and `recommendation`), `route_taken`, `sources`, and timestamped `action_trace`.

## Stack & Project Structure
- **AWS SAM CLI (`template.yaml` + `sam local start-api`)**: `GET /health`, `POST /ingest`, `POST /run`.
- **Strands Agents**: Top-level validation orchestrator (`src/run.py`).
- **OpenSearch (`docker-compose.yml`)**: Local two-bucket vector/text store (`validator-reference`, `validator-target`).
- **FastEmbed**: Local chunk/query embeddings (`FASTEMBED_MODEL`, default `BAAI/bge-large-en-v1.5`; use `BAAI/bge-small-en-v1.5` on low-RAM machines).
- **Companion Browser Worker (`worker/`)**: `worker/stagehand_worker.py`, `worker/flow.py`, `worker/stagehand_tool.py` on port `8001` (`crewai`, `stagehand`, `playwright` using `/usr/bin/chromium`).
- **Golden Fixtures (`fixtures/`)**: `reference_winter_hacks.md` and `target_draft.md` (matching `Validation_Spec.md`).

## Quick Start (Local)
1. Start local OpenSearch:
   ```bash
   sudo systemctl start docker   # if Docker daemon is stopped
   docker compose up -d
   ```
2. Copy `.env.example` to `.env` and add optional API keys (`FIRECRAWL_API_KEY`, `OPENAI_API_KEY`).
3. Start Ollama (if using local LLM models) and the companion browser worker:
   ```bash
   ollama serve &
   worker/.venv/bin/python worker/stagehand_worker.py --port 8001 &
   ```
4. Build and start the SAM Local API:
   ```bash
   sam build --use-container
   sam local start-api --port 3000 \
     --add-host host.docker.internal:host-gateway \
     --warm-containers LAZY \
     --parameter-overrides FirecrawlApiKey="$FIRECRAWL_API_KEY" OpenAiApiKey="$OPENAI_API_KEY"
   ```
   *(On Linux Docker Engine, `--add-host host.docker.internal:host-gateway` lets the Lambda container reach OpenSearch on port `9200`. If host firewall blocks bridge traffic to Ollama `:11434` or the worker `:8001`, allow the Docker bridge interface or run Ollama with `OLLAMA_HOST=0.0.0.0:11434`.)*
5. Start the Vite + React + Tailwind frontend:
   ```bash
   cd frontend && npm install && npm run dev
   ```
   Open `http://localhost:5173` (Vite proxies `/api/*` → `http://localhost:3000/*`).
6. Run tests:
   ```bash
   .venv/bin/pytest tests/test_phase1_ingest.py -v -s
   .venv/bin/pytest tests/test_phase2_pipeline.py -v -s
   FASTEMBED_MODEL=BAAI/bge-small-en-v1.5 .venv/bin/pytest tests/test_e2e_golden.py -v -s
   ```

## Attributions & Credits
- Inspired by and adapted from patterns in [AI Engineering Hub](https://github.com/patchy631/ai-engineering-hub) (`firecrawl-agent` and `web-browsing-agent`).
- Built with assistance from Antigravity AI coding assistant.
- Licensed under the [MIT License](LICENSE).
