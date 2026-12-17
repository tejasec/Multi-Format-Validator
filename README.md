# WebAuto — Autonomous Corrective RAG & Web Action Agent

An **Autonomous Research & Web Action Assistant** built for **Winter Hacks (Dec 17–20, 2026)** on a local-first AWS open-source stack.

## Problem & Solution
Users upload reference PDFs (product docs, policies, vendor specs) and ask natural-language questions. WebAuto:
1. **Checks local indexed PDFs first** (Corrective RAG).
2. **Falls back to FireCrawl live web search** when local chunks fail relevance filtering.
3. **Dispatches a CrewAI + Stagehand + Playwright browser agent** when `allow_browser_action` is enabled and live DOM interaction or extraction is required.
4. Returns a unified, source-attributed answer with `route_taken`, `sources`, and `action_trace`.

## Architecture & AWS Stack (Local-First)
- **AWS SAM CLI (`template.yaml` + `sam local start-api`)**: Local serverless API runner backed by Docker.
- **Strands Agents**: Top-level orchestration routing between Local RAG, FireCrawl fallback, and Browser Action.
- **OpenSearch / LocalStack**: Local vector/document indexing and optional S3/DynamoDB emulation.

### Endpoints
- `GET /health` — Health check confirming SAM API, OpenSearch, and Ollama configuration.
- `POST /ingest` — Accepts `{ "filename": "...", "file_base64": "..." }`, extracts PDF chunks, and indexes them.
- `POST /run` — Accepts `{ "query": "...", "allow_browser_action": false, "target_url": null }` and runs the Corrective RAG + optional browser action pipeline.

## Quick Start (Local)
1. Copy `.env.example` to `.env` and fill in any API keys (`FIRECRAWL_API_KEY`, `OPENAI_API_KEY`).
2. Build the SAM application:
   ```bash
   sam build --use-container
   ```
3. Start the local API:
   ```bash
   sam local start-api
   ```
4. Test `/health` and `/run`:
   ```bash
   curl http://127.0.0.1:3000/health
   curl -X POST http://127.0.0.1:3000/run \
     -H "Content-Type: application/json" \
     -d '{"query": "Check latest pricing on example.com", "allow_browser_action": true}'
   ```

## Attributions & Credits
- Inspired by and adapted from patterns in [AI Engineering Hub](https://github.com/patchy631/ai-engineering-hub) (`firecrawl-agent` and `web-browsing-agent`).
- Built with assistance from Antigravity AI coding assistant.
- Licensed under the [MIT License](LICENSE).
