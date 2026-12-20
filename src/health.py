"""GET /health handler — reports SAM API, OpenSearch, Ollama, and browser worker status."""

from __future__ import annotations

import logging
import os

import requests
from shared import (
    check_opensearch_health,
    get_embedding_model_name,
    get_firecrawl_api_key,
    get_logger,
    get_ollama_base_url,
    get_openai_api_key,
    get_stagehand_worker_url,
    json_response,
    log_event,
)

logger = get_logger("multi_format_validator.health")


def _check_http_service(url: str, timeout_s: float = 1.5) -> dict:
    try:
        resp = requests.get(url, timeout=timeout_s)
        return {"reachable": resp.status_code < 500, "status_code": resp.status_code, "url": url}
    except Exception as exc:
        return {"reachable": False, "url": url, "error": str(exc)}


def lambda_handler(event, context):
    opensearch = check_opensearch_health()
    ollama_url = get_ollama_base_url()
    worker_url = get_stagehand_worker_url()
    ollama = _check_http_service(f"{ollama_url}/api/tags")
    worker = _check_http_service(f"{worker_url}/health")

    body = {
        "status": "ok",
        "service": "multi-format-validator",
        "opensearch_url": opensearch["url"],
        "opensearch": opensearch,
        "ollama_base_url": ollama_url,
        "ollama": ollama,
        "stagehand_worker_url": worker_url,
        "stagehand_worker": worker,
        "embedding_model": get_embedding_model_name(),
        "firecrawl_configured": bool(get_firecrawl_api_key()),
        "llm_configured": bool(get_openai_api_key()) or ollama["reachable"],
    }
    log_event(
        logger,
        logging.INFO,
        "Health check executed",
        opensearch_reachable=opensearch["reachable"],
        ollama_reachable=ollama["reachable"],
        worker_reachable=worker["reachable"],
    )
    return json_response(200, body)
