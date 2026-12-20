"""Multi-Format Validator MCP Server Wrapper (using mcp 2.x MCPServer over stdio).

Exposes the local AWS SAM API endpoints as MCP tools so external agents
(Claude Desktop, Cursor, Antigravity) can ingest documents, run validation,
inspect entity memory, and browse persisted report history.

Usage:
    .venv/bin/python mcp_server.py
"""

from __future__ import annotations

import json
import os
from typing import Any

import requests
from mcp.server.mcpserver import MCPServer

API_BASE = os.getenv("MULTI_FORMAT_VALIDATOR_API_URL", "http://127.0.0.1:3000").rstrip("/")
REQUEST_TIMEOUT = float(os.getenv("MULTI_FORMAT_VALIDATOR_MCP_TIMEOUT", "120"))

mcp = MCPServer(
    name="multi-format-validator",
    instructions=(
        "Tools for ingesting reference/target documents and auditing drafts for "
        "conflicts, outdated rules, missing fields, and broken links via Multi-Format Validator."
    ),
)


def _request_json(method: str, path: str, **kwargs: Any) -> str:
    url = f"{API_BASE}{path}"
    try:
        resp = requests.request(method, url, timeout=REQUEST_TIMEOUT, **kwargs)
        try:
            payload = resp.json()
        except Exception:
            payload = {"status_code": resp.status_code, "body": resp.text[:500]}
        if resp.status_code >= 400:
            return json.dumps({"ok": False, "status_code": resp.status_code, "error": payload}, ensure_ascii=False)
        return json.dumps(payload, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "url": url, "error": str(exc)}, ensure_ascii=False)


@mcp.tool()
def health_check() -> str:
    """Check health of AWS SAM Local API, OpenSearch, Ollama, and browser worker."""
    return _request_json("GET", "/health")


@mcp.tool()
def list_documents(bucket: str = "") -> str:
    """List indexed documents grouped by OpenSearch bucket ('reference', 'target', or both)."""
    params = {"bucket": bucket} if bucket else None
    return _request_json("GET", "/documents", params=params)


@mcp.tool()
def ingest_document(
    bucket: str,
    source_type: str,
    filename: str = "",
    raw_text: str = "",
    url: str = "",
    file_base64: str = "",
) -> str:
    """Ingest a document or URL into the 'reference' or 'target' OpenSearch bucket."""
    body: dict[str, Any] = {"bucket": bucket, "source_type": source_type}
    if filename:
        body["filename"] = filename
    if raw_text:
        body["raw_text"] = raw_text
    if url:
        body["url"] = url
    if file_base64:
        body["file_base64"] = file_base64
    return _request_json("POST", "/ingest", json=body)


@mcp.tool()
def validate_input(
    query: str,
    allow_browser_action: bool = False,
    target_url: str = "",
    target_doc_id: str = "",
    domain: str = "auto",
    llm_provider: str = "auto",
    ollama_model: str = "",
) -> str:
    """Run the 4-stage validation pipeline and return Verified / Conflicts / Missing JSON."""
    body: dict[str, Any] = {
        "query": query,
        "allow_browser_action": allow_browser_action,
        "domain": domain,
        "llm_provider": llm_provider,
    }
    if target_url:
        body["target_url"] = target_url
    if target_doc_id:
        body["target_doc_id"] = target_doc_id
    if ollama_model:
        body["ollama_model"] = ollama_model
    return _request_json("POST", "/run", json=body)


@mcp.tool()
def list_reports(limit: int = 20) -> str:
    """List persisted validation reports from LocalStack DynamoDB (when enabled)."""
    return _request_json("GET", "/reports", params={"limit": limit})


@mcp.tool()
def list_memory_entities(limit: int = 50) -> str:
    """List verified entities recalled across audits from OpenSearch validator-memory."""
    return _request_json("GET", "/memory", params={"limit": limit})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
