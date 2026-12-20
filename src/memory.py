"""Persistent Entity Memory backed by OpenSearch (`validator-memory` index).

Stores recurring verified entities (event names, URLs, date windows, timezones) from
validation runs so future audits can recall prior verified context with zero extra containers.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import Any

from shared import (
    OpenSearchUnavailableError,
    get_logger,
    get_opensearch_client,
    get_opensearch_url,
    json_response,
    log_event,
    utc_now_iso,
)

logger = get_logger("multi_format_validator.memory")

_TZ_RE = re.compile(r"\b(?:IST|UTC|GMT|EST|EDT|PST|PDT|CST|CDT|BST|CET|JST|SGT)\b")
_URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
_DATE_WIN_RE = re.compile(
    r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2}(?:[–—-]\d{1,2})?,?\s*\d{4}\b",
    re.IGNORECASE,
)


def get_memory_index() -> str:
    return os.getenv("OPENSEARCH_MEMORY_INDEX", "validator-memory")


def _ensure_memory_index(client, index_name: str) -> None:
    if client.indices.exists(index=index_name):
        return
    client.indices.create(
        index=index_name,
        body={
            "settings": {"index": {"number_of_shards": 1, "number_of_replicas": 0}},
            "mappings": {
                "properties": {
                    "entity_id": {"type": "keyword"},
                    "entity_type": {"type": "keyword"},
                    "key": {"type": "keyword"},
                    "value": {"type": "text"},
                    "source": {"type": "keyword"},
                    "seen_count": {"type": "integer"},
                    "last_seen": {"type": "date"},
                }
            },
        },
    )


def extract_entities_from_report(report: dict[str, Any]) -> list[dict[str, str]]:
    """Derive reusable verified entity records from a completed validation report."""
    entities: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(entity_type: str, value: str, source: str) -> None:
        val = value.strip()
        if not val:
            return
        dedup_key = f"{entity_type}:{val.lower()}"
        if dedup_key in seen:
            return
        seen.add(dedup_key)
        entities.append({"entity_type": entity_type, "key": val.lower()[:80], "value": val[:240], "source": source})

    for v in report.get("verified") or []:
        src = str(v.get("matched_source") or "")
        evidence = str(v.get("evidence") or "")
        claim = str(v.get("claim") or "")
        for m in _DATE_WIN_RE.finditer(evidence):
            _add("date_window", m.group(0), src)
        for m in _TZ_RE.finditer(evidence):
            _add("timezone", m.group(0).upper(), src)
        for m in _URL_RE.finditer(claim):
            _add("url", m.group(0), src)

    return entities


def persist_verified_entities(report: dict[str, Any]) -> int:
    """Upsert verified entities into OpenSearch `validator-memory`. Non-fatal on errors."""
    entities = extract_entities_from_report(report)
    if not entities:
        return 0
    try:
        index_name = get_memory_index()
        client = get_opensearch_client()
        if not client.ping():
            return 0
        _ensure_memory_index(client, index_name)
        now = utc_now_iso()
        stored = 0
        for ent in entities:
            eid = hashlib.sha256(f"{ent['entity_type']}:{ent['key']}".encode("utf-8")).hexdigest()[:16]
            seen_count = 1
            try:
                existing = client.get(index=index_name, id=eid)
                seen_count = int((existing.get("_source") or {}).get("seen_count") or 0) + 1
            except Exception:
                pass
            doc = {
                "entity_id": eid,
                "entity_type": ent["entity_type"],
                "key": ent["key"],
                "value": ent["value"],
                "source": ent["source"],
                "seen_count": seen_count,
                "last_seen": now,
            }
            client.index(index=index_name, id=eid, body=doc)
            stored += 1
        client.indices.refresh(index=index_name)
        log_event(logger, logging.INFO, "Persisted entity memory", index=index_name, count=stored)
        return stored
    except Exception as exc:
        log_event(logger, logging.WARNING, "Entity memory persist skipped", error=str(exc))
        return 0


def recall_entities(target_text: str, limit: int = 10) -> list[dict[str, Any]]:
    """Return prior entities whose value or source overlaps the target text."""
    try:
        index_name = get_memory_index()
        client = get_opensearch_client()
        if not client.ping() or not client.indices.exists(index=index_name):
            return []
        resp = client.search(
            index=index_name,
            body={"size": 50, "query": {"match_all": {}}, "sort": [{"last_seen": {"order": "desc"}}]},
        )
        low_text = target_text.lower()
        hits = [h.get("_source") or {} for h in resp.get("hits", {}).get("hits", [])]
        matched = [
            h for h in hits
            if (h.get("value") and str(h["value"]).lower() in low_text)
            or (h.get("entity_type") in {"date_window", "timezone"} and h.get("seen_count", 0) >= 1)
        ]
        return matched[:limit]
    except Exception as exc:
        log_event(logger, logging.WARNING, "Entity memory recall skipped", error=str(exc))
        return []


def list_entities(limit: int = 50) -> list[dict[str, Any]]:
    index_name = get_memory_index()
    client = get_opensearch_client()
    try:
        if not client.ping():
            raise OpenSearchUnavailableError(f"Cannot connect to OpenSearch at {get_opensearch_url()}")
        if not client.indices.exists(index=index_name):
            return []
        resp = client.search(
            index=index_name,
            body={"size": limit, "query": {"match_all": {}}, "sort": [{"last_seen": {"order": "desc"}}]},
        )
        return [h.get("_source") or {} for h in resp.get("hits", {}).get("hits", [])]
    except OpenSearchUnavailableError:
        raise
    except Exception as exc:
        raise OpenSearchUnavailableError(f"OpenSearch error reading memory index: {exc}") from exc


def lambda_handler(event, context):
    params = (event or {}).get("queryStringParameters") or {}
    raw_limit = params.get("limit", "50")
    try:
        limit = max(1, min(200, int(raw_limit)))
    except ValueError:
        return json_response(400, {"error": "'limit' must be an integer between 1 and 200"})
    try:
        entities = list_entities(limit=limit)
        log_event(logger, logging.INFO, "Listed entity memory", count=len(entities))
        return json_response(200, {"index": get_memory_index(), "entities": entities})
    except OpenSearchUnavailableError as exc:
        return json_response(503, {"error": str(exc), "opensearch_url": get_opensearch_url()})
    except Exception as exc:
        return json_response(500, {"error": str(exc)})
