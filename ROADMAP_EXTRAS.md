# WebAuto — Optional Extras & Post-Hackathon Roadmap

These high-value enhancements are intentionally deferred out of the core Winter Hacks 2026 submission so the MVP stays focused, fast, and reliable (*"one feature that runs beats five that almost do"*).

---

## 1. LocalStack Persistence (S3 + DynamoDB)
- **What:** Run LocalStack alongside OpenSearch to emulate **Amazon S3** (storing raw uploaded PDFs, DOCX files, scraped web snapshots, and Playwright screenshots) and **Amazon DynamoDB** (persisting validation report history, `route_taken` metrics, and `action_trace` logs across restarts).
- **Why deferred:** OpenSearch already persists indexed chunks cleanly for the hackathon demo; adding LocalStack adds another container (~500 MB–1 GB RAM) without changing core validation accuracy.
- **How to add later:**
  - Add a `localstack` service (`SERVICES=s3,dynamodb`) to `docker-compose.yml` on port `4566`.
  - Use `boto3` with `endpoint_url=os.getenv("LOCALSTACK_URL")` in `src/ingest.py` (put raw object to S3) and `src/run.py` (put report item to DynamoDB).
  - Add `GET /reports` endpoint to browse past audits in the UI.
- **Effort:** ~2–3 hours.

## 2. MCP Server Wrapper
- **What:** Expose `ingest_document`, `list_documents`, and `validate_input` as **Model Context Protocol (MCP)** tools so external clients (Claude Desktop, Cursor, Antigravity) can invoke WebAuto directly.
- **Reference:** *MCP Agentic RAG Firecrawl* and *Stagehand × MCP-Use* patterns in `patchy631/ai-engineering-hub`.
- **How to add later:** Create `mcp_server.py` using `mcp` (already installed in `.venv`), forwarding tool calls to `http://localhost:3000` (`GET /documents`, `POST /ingest`, `POST /run`).
- **Effort:** ~1–2 hours.

## 3. Persistent Conversation & Entity Memory
- **What:** Remember previously uploaded briefs, known URLs, recurring event names, and team preferences across validation runs (inspired by *Agent with MCP Memory* / *Zep Memory Assistant*).
- **How to add later:** Store lightweight entity summaries per project/workspace in OpenSearch (or DynamoDB) and inject matching prior corrections into the Strands Agent prompt.
- **Effort:** ~2–4 hours.

## 4. LiteLLM Multi-Provider UI Switcher
- **What:** Runtime dropdown in the UI to toggle between **OpenAI**, **local Ollama (`qwen3:4b`, `gemma4:12b`)**, **Anthropic**, or **Gemini-compatible** models without editing `.env`.
- **Note:** Backend already implements the automatic **OpenAI → local Ollama → deterministic** fallback chain (`src/shared.py:call_llm_json`).
- **Effort:** ~1–2 hours.

## 5. Custom Containerized Lambda & AWS Cloud Deployment
- **What:** Package `FastEmbed` model weights (or ONNX quantized `BAAI/bge-small-en-v1.5`) and `Playwright`/`Stagehand` into Docker-image Lambda functions (`PackageType: Image`), or deploy the stack to **AWS Lambda + Amazon API Gateway + Amazon OpenSearch Serverless**.
- **Benefit:** Eliminates cold-start model downloads and enables zero-setup cloud hosting.
- **Effort:** ~4–6 hours (requires active AWS cloud account).

## 6. Scheduled / Webhook Re-Validation (Drift Alerts)
- **What:** Re-run validation on published announcements on a cron schedule (e.g., EventBridge Scheduler) or GitHub/webhook trigger and alert organizers if live registration pages change dates, deadlines, or rules.
- **Effort:** ~3–4 hours.

## 7. Side-by-Side Revision Diff & Rich Exports (PDF / SARIF)
- **What:** Compare two versions of a target draft to show which conflicts/missing fields were resolved, and export reports as formatted PDF or SARIF annotations for CI/CD doc checks.
- **Effort:** ~2–3 hours.
