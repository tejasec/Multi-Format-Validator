"""Shared configuration, enums, structured logging, embeddings, and OpenSearch helpers."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from typing import Any

# ---------------------------------------------------------------------------
# Shared Enums (Validation_Spec.md §1)
# ---------------------------------------------------------------------------

VALID_BUCKETS: frozenset[str] = frozenset({"reference", "target"})
VALID_SOURCE_TYPES: frozenset[str] = frozenset(
    {"pdf", "text", "markdown", "docx", "csv", "json", "url"}
)
VALID_SEVERITIES: frozenset[str] = frozenset({"high", "medium", "low"})

ROUTE_LOCAL_DOCS = "Local Docs"
ROUTE_FIRECRAWL = "FireCrawl Web Fallback"
ROUTE_BROWSER = "Stagehand Browser Action"

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-large-en-v1.5"
DEFAULT_EMBEDDING_DIM = 1024


# ---------------------------------------------------------------------------
# Structured Logging (No Silent Failures)
# ---------------------------------------------------------------------------


def _is_verbose() -> bool:
    return os.getenv("VERBOSE", "true").lower() in {"1", "true", "yes", "on"}


class StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": utc_now_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "structured", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(StructuredFormatter())
        logger.addHandler(handler)
    level_name = os.getenv("LOG_LEVEL", "INFO" if _is_verbose() else "WARNING").upper()
    logger.setLevel(getattr(logging, level_name, logging.INFO))
    logger.propagate = False
    return logger


def log_event(logger: logging.Logger, level: int, message: str, **fields: Any) -> None:
    logger.log(level, message, extra={"structured": fields})


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def json_response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        },
        "body": json.dumps(body, ensure_ascii=False),
    }


def slugify(text: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return cleaned[:max_len] or "section"


# ---------------------------------------------------------------------------
# Environment / Index Configuration
# ---------------------------------------------------------------------------


def get_opensearch_url() -> str:
    return os.getenv("OPENSEARCH_URL", "http://localhost:9200").rstrip("/")


def get_index_name(bucket: str) -> str:
    bucket_norm = (bucket or "").strip().lower()
    if bucket_norm == "reference":
        return os.getenv("OPENSEARCH_REFERENCE_INDEX", "validator-reference")
    if bucket_norm == "target":
        return os.getenv("OPENSEARCH_TARGET_INDEX", "validator-target")
    raise ValueError(f"Invalid bucket '{bucket}'. Expected one of: {sorted(VALID_BUCKETS)}")


def get_embedding_model_name() -> str:
    return os.getenv("FASTEMBED_MODEL", DEFAULT_EMBEDDING_MODEL)


def get_ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")


def get_ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL", "qwen3:4b")


def get_stagehand_worker_url() -> str:
    return os.getenv("STAGEHAND_WORKER_URL", "http://localhost:8001").rstrip("/")


def get_firecrawl_api_key() -> str:
    return os.getenv("FIRECRAWL_API_KEY", "").strip()


def get_openai_api_key() -> str:
    return (
        os.getenv("OPENAI_API_KEY")
        or os.getenv("PRUNE_API_KEY")
        or os.getenv("MODEL_API_KEY")
        or ""
    ).strip()


def get_openai_base_url() -> str:
    raw = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/")
    return raw


def get_openai_model() -> str:
    return (os.getenv("OPENAI_MODEL") or "gpt-4o-mini").strip()


# ---------------------------------------------------------------------------
# FastEmbed Lazy Singleton
# ---------------------------------------------------------------------------

_EMBEDDING_MODELS: dict[str, Any] = {}
_LOG = get_logger("multi_format_validator.shared")


def get_embedding_model(model_name: str | None = None):
    name = model_name or get_embedding_model_name()
    if name not in _EMBEDDING_MODELS:
        from fastembed import TextEmbedding

        start = time.monotonic()
        log_event(_LOG, logging.INFO, "Loading FastEmbed model", model_name=name)
        _EMBEDDING_MODELS[name] = TextEmbedding(model_name=name)
        elapsed_ms = round((time.monotonic() - start) * 1000, 1)
        log_event(
            _LOG,
            logging.INFO,
            "FastEmbed model loaded",
            model_name=name,
            elapsed_ms=elapsed_ms,
        )
    return _EMBEDDING_MODELS[name]


def embed_texts(texts: list[str], model_name: str | None = None) -> list[list[float]]:
    if not texts:
        return []
    name = model_name or get_embedding_model_name()
    model = get_embedding_model(name)
    start = time.monotonic()
    vectors = [list(map(float, vec)) for vec in model.embed(texts)]
    elapsed_ms = round((time.monotonic() - start) * 1000, 1)
    log_event(
        _LOG,
        logging.INFO,
        "Embedded texts with FastEmbed",
        model_name=name,
        count=len(vectors),
        dim=len(vectors[0]) if vectors else 0,
        elapsed_ms=elapsed_ms,
    )
    return vectors


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


# ---------------------------------------------------------------------------
# OpenSearch Client & Two-Bucket Index Helpers
# ---------------------------------------------------------------------------


class OpenSearchUnavailableError(RuntimeError):
    """Raised when the local OpenSearch service cannot be reached."""


def get_opensearch_client():
    from opensearchpy import OpenSearch

    url = get_opensearch_url()
    timeout = float(os.getenv("OPENSEARCH_TIMEOUT", "10"))
    return OpenSearch(
        hosts=[url],
        http_compress=True,
        use_ssl=url.startswith("https://"),
        verify_certs=False,
        ssl_assert_hostname=False,
        ssl_show_warn=False,
        timeout=timeout,
        max_retries=1,
        retry_on_timeout=False,
    )


def check_opensearch_health() -> dict[str, Any]:
    url = get_opensearch_url()
    try:
        client = get_opensearch_client()
        info = client.info()
        health = client.cluster.health()
        return {
            "reachable": True,
            "url": url,
            "cluster_name": info.get("cluster_name"),
            "status": health.get("status"),
            "version": (info.get("version") or {}).get("number"),
        }
    except Exception as exc:
        log_event(
            _LOG,
            logging.WARNING,
            "OpenSearch health check failed",
            opensearch_url=url,
            error=str(exc),
        )
        return {
            "reachable": False,
            "url": url,
            "error": str(exc),
        }


def ensure_index(client, index_name: str, embedding_dim: int) -> None:
    """Create the OpenSearch index if missing (with k-NN vector mapping when supported)."""
    try:
        if client.indices.exists(index=index_name):
            return
    except Exception as exc:
        raise OpenSearchUnavailableError(
            f"Cannot connect to OpenSearch at {get_opensearch_url()}: {exc}. "
            "Start local OpenSearch with: docker compose up -d"
        ) from exc

    knn_body = {
        "settings": {
            "index": {
                "knn": True,
                "number_of_shards": 1,
                "number_of_replicas": 0,
            }
        },
        "mappings": {
            "properties": {
                "chunk_id": {"type": "keyword"},
                "bucket": {"type": "keyword"},
                "source_type": {"type": "keyword"},
                "filename": {"type": "keyword"},
                "source_url": {"type": "keyword"},
                "section": {"type": "keyword"},
                "heading": {"type": "text"},
                "content": {"type": "text"},
                "indexed_at": {"type": "date"},
                "embedding": {
                    "type": "knn_vector",
                    "dimension": embedding_dim,
                    "method": {
                        "name": "hnsw",
                        "space_type": "cosinesimil",
                        "engine": "nmslib",
                    },
                },
            }
        },
    }

    fallback_body = {
        "settings": {"index": {"number_of_shards": 1, "number_of_replicas": 0}},
        "mappings": {
            "properties": {
                "chunk_id": {"type": "keyword"},
                "bucket": {"type": "keyword"},
                "source_type": {"type": "keyword"},
                "filename": {"type": "keyword"},
                "source_url": {"type": "keyword"},
                "section": {"type": "keyword"},
                "heading": {"type": "text"},
                "content": {"type": "text"},
                "indexed_at": {"type": "date"},
                "embedding": {"type": "float", "index": False},
            }
        },
    }

    try:
        client.indices.create(index=index_name, body=knn_body)
        log_event(
            _LOG,
            logging.INFO,
            "Created OpenSearch k-NN index",
            index=index_name,
            dimension=embedding_dim,
        )
    except Exception as exc:
        log_event(
            _LOG,
            logging.WARNING,
            "k-NN index creation failed; retrying with standard mapping (client-side cosine scoring)",
            index=index_name,
            error=str(exc),
        )
        client.indices.create(index=index_name, body=fallback_body)


def search_bucket(
    bucket: str,
    query_text: str,
    top_k: int = 5,
    query_vector: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Hybrid search (k-NN + BM25 fallback) against a single OpenSearch bucket."""
    index_name = get_index_name(bucket)
    client = get_opensearch_client()
    try:
        if not client.indices.exists(index=index_name):
            log_event(
                _LOG,
                logging.WARNING,
                "OpenSearch bucket index does not exist yet",
                bucket=bucket,
                index=index_name,
            )
            return []
    except Exception as exc:
        raise OpenSearchUnavailableError(
            f"Cannot connect to OpenSearch at {get_opensearch_url()}: {exc}. "
            "Start local OpenSearch with: docker compose up -d"
        ) from exc

    if query_vector is None:
        query_vector = embed_texts([query_text])[0]

    # Try native k-NN query first
    try:
        resp = client.search(
            index=index_name,
            body={
                "size": top_k,
                "_source": {"excludes": ["embedding"]},
                "query": {
                    "knn": {
                        "embedding": {
                            "vector": query_vector,
                            "k": top_k,
                        }
                    }
                },
            },
        )
        hits = resp.get("hits", {}).get("hits", [])
        results = []
        for h in hits:
            src = h.get("_source", {})
            results.append(
                {
                    "id": h.get("_id"),
                    "score": float(h.get("_score") or 0.0),
                    **src,
                }
            )
        log_event(
            _LOG,
            logging.INFO,
            "OpenSearch k-NN search completed",
            bucket=bucket,
            index=index_name,
            hits=len(results),
        )
        return results
    except Exception as exc:
        log_event(
            _LOG,
            logging.WARNING,
            "OpenSearch k-NN query failed; falling back to BM25 + cosine re-rank",
            bucket=bucket,
            index=index_name,
            error=str(exc),
        )

    resp = client.search(
        index=index_name,
        body={
            "size": max(top_k * 3, 20),
            "query": {
                "bool": {
                    "should": [{"match": {"content": query_text}}],
                    "minimum_should_match": 0,
                }
            },
        },
    )
    hits = resp.get("hits", {}).get("hits", [])
    scored: list[dict[str, Any]] = []
    for h in hits:
        src = h.get("_source", {})
        vec = src.pop("embedding", None)
        sim = cosine_similarity(query_vector, vec) if isinstance(vec, list) else 0.0
        scored.append({"id": h.get("_id"), "score": round(sim, 6), **src})
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:top_k]


def fetch_bucket_documents(bucket: str, doc_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """Fetch documents from the target or reference OpenSearch bucket."""
    index_name = get_index_name(bucket)
    client = get_opensearch_client()
    try:
        if not client.indices.exists(index=index_name):
            return []
        if doc_id:
            resp = client.search(
                index=index_name,
                body={
                    "size": limit,
                    "_source": {"excludes": ["embedding"]},
                    "query": {
                        "bool": {
                            "should": [
                                {"term": {"_id": doc_id}},
                                {"term": {"chunk_id": doc_id}},
                                {"term": {"filename": doc_id}},
                            ],
                            "minimum_should_match": 1,
                        }
                    },
                },
            )
        else:
            resp = client.search(
                index=index_name,
                body={
                    "size": limit,
                    "_source": {"excludes": ["embedding"]},
                    "query": {"match_all": {}},
                    "sort": [{"indexed_at": {"order": "desc"}}],
                },
            )
    except Exception as exc:
        raise OpenSearchUnavailableError(
            f"Cannot connect to OpenSearch at {get_opensearch_url()}: {exc}. "
            "Start local OpenSearch with: docker compose up -d"
        ) from exc

    return [
        {"id": h.get("_id"), **(h.get("_source") or {})}
        for h in resp.get("hits", {}).get("hits", [])
    ]


# ---------------------------------------------------------------------------
# FireCrawl Helper (v4+ and v1 compatible, explicit errors)
# ---------------------------------------------------------------------------


class FireCrawlUnavailableError(RuntimeError):
    """Raised when FireCrawl API key is missing or request fails/times out."""


def firecrawl_scrape_markdown(url: str, timeout_s: int = 30) -> str:
    api_key = get_firecrawl_api_key()
    if not api_key:
        raise FireCrawlUnavailableError(
            "FireCrawl unavailable: FIRECRAWL_API_KEY is not set. "
            "Set FIRECRAWL_API_KEY in .env or pass --parameter-overrides FirecrawlApiKey=..."
        )
    try:
        from firecrawl import FirecrawlApp

        app = FirecrawlApp(api_key=api_key)
        if hasattr(app, "scrape"):
            result = app.scrape(url, formats=["markdown"], timeout=timeout_s * 1000)
        else:
            result = app.scrape_url(url, params={"formats": ["markdown"]})
        markdown = getattr(result, "markdown", None)
        if markdown is None and isinstance(result, dict):
            markdown = result.get("markdown") or (result.get("data") or {}).get("markdown")
        if not markdown:
            raise FireCrawlUnavailableError(f"FireCrawl returned empty markdown for {url}")
        return str(markdown)
    except FireCrawlUnavailableError:
        raise
    except Exception as exc:
        raise FireCrawlUnavailableError(f"FireCrawl scrape failed for {url}: {exc}") from exc


def firecrawl_search(query: str, limit: int = 3, timeout_s: int = 25) -> list[dict[str, Any]]:
    api_key = get_firecrawl_api_key()
    if not api_key:
        raise FireCrawlUnavailableError(
            "FireCrawl unavailable: FIRECRAWL_API_KEY is not set. "
            "Live web search fallback skipped."
        )
    try:
        from firecrawl import FirecrawlApp

        app = FirecrawlApp(api_key=api_key)
        result = app.search(query, limit=limit, timeout=timeout_s * 1000)
        items: list[Any] = []
        if hasattr(result, "web") and result.web:
            items = list(result.web)
        elif hasattr(result, "data") and result.data:
            items = list(result.data)
        elif isinstance(result, dict):
            items = result.get("web") or result.get("data") or []

        normalized: list[dict[str, Any]] = []
        for item in items:
            if isinstance(item, dict):
                url = item.get("url") or ""
                title = item.get("title") or url
                desc = item.get("description") or item.get("markdown") or ""
            else:
                url = getattr(item, "url", "") or ""
                title = getattr(item, "title", "") or url
                desc = getattr(item, "description", "") or getattr(item, "markdown", "") or ""
            if url or desc:
                normalized.append({"url": url, "title": title, "snippet": str(desc)[:1000]})
        return normalized
    except FireCrawlUnavailableError:
        raise
    except Exception as exc:
        raise FireCrawlUnavailableError(f"FireCrawl search failed for '{query}': {exc}") from exc


# ---------------------------------------------------------------------------
# Bucket Summary Listing (GET /documents)
# ---------------------------------------------------------------------------


def list_bucket_summaries(bucket: str, limit: int = 500) -> list[dict[str, Any]]:
    """Return grouped document summaries from a single OpenSearch bucket."""
    index_name = get_index_name(bucket)
    docs = fetch_bucket_documents(bucket, limit=limit)
    grouped: dict[str, dict[str, Any]] = {}
    for d in docs:
        name = d.get("filename") or d.get("source_url") or d.get("id") or "document"
        entry = grouped.get(name)
        indexed_at = d.get("indexed_at") or ""
        if entry is None:
            grouped[name] = {
                "bucket": bucket,
                "filename": name,
                "source_type": d.get("source_type") or "text",
                "source_url": d.get("source_url") or "",
                "chunk_count": 1,
                "index": index_name,
                "indexed_at": indexed_at,
            }
        else:
            entry["chunk_count"] += 1
            if indexed_at > (entry["indexed_at"] or ""):
                entry["indexed_at"] = indexed_at
    summaries = list(grouped.values())
    summaries.sort(key=lambda item: item.get("indexed_at") or "", reverse=True)
    return summaries


# ---------------------------------------------------------------------------
# Lightweight Link-Rot & Redirect Probe
# ---------------------------------------------------------------------------


def check_url_health(url: str, timeout_s: float = 5.0) -> dict[str, Any]:
    """Probe an HTTP(S) URL for broken status codes, redirects, or network failures."""
    import requests

    headers = {"User-Agent": "Multi-Format-Validator/1.0 (+WinterHacks2026)"}
    try:
        resp = requests.head(url, allow_redirects=True, timeout=timeout_s, headers=headers)
        if resp.status_code in {405, 403, 400}:
            resp = requests.get(
                url, allow_redirects=True, timeout=timeout_s, headers=headers, stream=True
            )
            resp.close()
        final_url = resp.url or url
        redirected = final_url.rstrip("/") != url.rstrip("/")
        ok = resp.status_code < 400
        return {
            "url": url,
            "ok": ok,
            "status_code": resp.status_code,
            "final_url": final_url,
            "redirected": redirected,
            "error": None if ok else f"HTTP {resp.status_code}",
        }
    except Exception as exc:
        log_event(_LOG, logging.WARNING, "URL health probe failed", url=url, error=str(exc))
        return {
            "url": url,
            "ok": False,
            "status_code": None,
            "final_url": None,
            "redirected": False,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# 3-Tier JSON LLM Helper (OpenAI -> local Ollama -> deterministic None)
# ---------------------------------------------------------------------------


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


VALID_LLM_PROVIDERS: frozenset[str] = frozenset({"auto", "openai", "ollama", "deterministic"})


def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    timeout_s: int = 30,
    provider_override: str = "auto",
    ollama_model_override: str | None = None,
) -> tuple[dict[str, Any] | None, str, str | None]:
    """Call LLM respecting provider_override ('auto'|'openai'|'ollama'|'deterministic').

    In 'auto' mode: OpenAI first -> local Ollama fallback -> deterministic (None).
    Returns (parsed_json_or_none, provider_label, error_notes_or_none).
    """
    import requests

    mode = (provider_override or "auto").strip().lower()
    if mode not in VALID_LLM_PROVIDERS:
        mode = "auto"

    if mode == "deterministic":
        return None, "deterministic", "LLM disabled by provider='deterministic'"

    errors: list[str] = []

    # Tier 1: OpenAI / OpenAI-compatible provider (Prune, Gemini, Groq, OpenRouter, etc.)
    openai_key = get_openai_api_key()
    if mode in {"auto", "openai"} and openai_key:
        model_id = get_openai_model()
        endpoint = f"{get_openai_base_url()}/chat/completions"
        try:
            body: dict[str, Any] = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0,
            }
            headers = {
                "Authorization": f"Bearer {openai_key}",
                "Content-Type": "application/json",
            }
            resp = requests.post(endpoint, headers=headers, json=body, timeout=timeout_s)
            if resp.status_code == 400 and "response_format" in (resp.text or "").lower():
                body.pop("response_format", None)
                resp = requests.post(endpoint, headers=headers, json=body, timeout=timeout_s)
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240]}")
            data = resp.json()
            content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
            parsed = _extract_json_object(content)
            if parsed is not None:
                log_event(
                    _LOG,
                    logging.INFO,
                    "LLM JSON call succeeded",
                    provider=f"openai/{model_id}",
                    base_url=get_openai_base_url(),
                )
                return parsed, f"openai/{model_id}", None
            raise ValueError(f"Non-JSON response from {endpoint}: {content[:160]}")
        except Exception as exc:
            err = f"openai failed ({exc})"
            errors.append(err)
            log_event(_LOG, logging.WARNING, "Cloud LLM failed; falling back if allowed", mode=mode, base_url=get_openai_base_url(), error=str(exc))
    elif mode == "openai" and not openai_key:
        errors.append("OPENAI_API_KEY / PRUNE_API_KEY not configured")

    # Tier 2: Local Ollama
    if mode in {"auto", "ollama"}:
        ollama_url = get_ollama_base_url()
        ollama_model = (ollama_model_override or "").strip() or get_ollama_model()
        try:
            resp = requests.post(
                f"{ollama_url}/api/chat",
                json={
                    "model": ollama_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": 0},
                },
                timeout=timeout_s,
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240]}")
            data = resp.json()
            content = (data.get("message") or {}).get("content", "")
            parsed = _extract_json_object(content)
            if parsed is not None:
                log_event(_LOG, logging.INFO, "LLM JSON call succeeded", provider=f"ollama/{ollama_model}")
                return parsed, f"ollama/{ollama_model}", ("; ".join(errors) or None)
            raise ValueError(f"Non-JSON response from Ollama: {content[:160]}")
        except Exception as exc:
            err = f"ollama failed ({exc})"
            errors.append(err)
            log_event(_LOG, logging.WARNING, "Ollama fallback unavailable; using deterministic mode", error=str(exc))

    # Tier 3: Deterministic fallback
    return None, "deterministic", "; ".join(errors) if errors else "No LLM configured"
