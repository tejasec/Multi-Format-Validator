"""GET /documents handler — lists indexed document summaries per OpenSearch bucket."""

from __future__ import annotations

import logging

from shared import (
    VALID_BUCKETS,
    OpenSearchUnavailableError,
    get_logger,
    get_opensearch_url,
    json_response,
    list_bucket_summaries,
    log_event,
)

logger = get_logger("multi_format_validator.documents")


def lambda_handler(event, context):
    params = (event or {}).get("queryStringParameters") or {}
    bucket_param = (params.get("bucket") or "").strip().lower()

    if bucket_param and bucket_param not in VALID_BUCKETS:
        return json_response(
            400,
            {"error": f"'bucket' query parameter must be one of {sorted(VALID_BUCKETS)}"},
        )

    try:
        buckets = [bucket_param] if bucket_param else ["reference", "target"]
        payload = {b: list_bucket_summaries(b) for b in buckets}
        log_event(
            logger,
            logging.INFO,
            "Listed OpenSearch bucket summaries",
            counts={b: len(v) for b, v in payload.items()},
        )
        return json_response(200, payload)
    except OpenSearchUnavailableError as exc:
        log_event(logger, logging.ERROR, "OpenSearch unavailable during /documents", error=str(exc))
        return json_response(503, {"error": str(exc), "opensearch_url": get_opensearch_url()})
    except Exception as exc:
        log_event(logger, logging.ERROR, "Unexpected /documents error", error=str(exc))
        return json_response(500, {"error": str(exc)})
