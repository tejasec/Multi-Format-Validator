"""GET /reports handler — returns persisted validation history from LocalStack DynamoDB."""

from __future__ import annotations

import logging

from shared import get_logger, json_response, log_event
from storage import list_reports

logger = get_logger("multi_format_validator.reports")


def lambda_handler(event, context):
    params = (event or {}).get("queryStringParameters") or {}
    raw_limit = params.get("limit", "20")
    try:
        limit = max(1, min(100, int(raw_limit)))
    except ValueError:
        return json_response(400, {"error": "'limit' must be an integer between 1 and 100"})

    result = list_reports(limit=limit)
    log_event(
        logger,
        logging.INFO,
        "Listed validation reports",
        enabled=result.get("enabled"),
        count=len(result.get("reports") or []),
    )
    return json_response(200, result)
