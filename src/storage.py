"""Optional LocalStack persistence (S3 raw inputs + DynamoDB validation report history).

Strictly opt-in: when LOCALSTACK_URL is unset or unreachable, every helper logs a clear
warning and returns {"stored": False, "reason": ...} without breaking /ingest or /run.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from typing import Any

from botocore.config import Config
from shared import get_logger, log_event, utc_now_iso

_LOG = get_logger("multi_format_validator.storage")


def get_localstack_url() -> str:
    return os.getenv("LOCALSTACK_URL", "").strip().rstrip("/")


def get_s3_bucket() -> str:
    return os.getenv("LOCALSTACK_S3_BUCKET", "multi-format-validator-inputs")


def get_dynamodb_table() -> str:
    return os.getenv("LOCALSTACK_DYNAMODB_TABLE", "multi-format-validator-reports")


def _boto_kwargs() -> dict[str, Any]:
    return {
        "endpoint_url": get_localstack_url(),
        "aws_access_key_id": os.getenv("AWS_ACCESS_KEY_ID", "test"),
        "aws_secret_access_key": os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
        "region_name": os.getenv("AWS_REGION", "us-east-1"),
        "config": Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 1}),
    }


def _get_s3_client():
    import boto3

    return boto3.client("s3", **_boto_kwargs())


def _get_dynamodb_resource():
    import boto3

    return boto3.resource("dynamodb", **_boto_kwargs())


def ensure_s3_bucket(client=None, bucket: str | None = None) -> str:
    s3 = client or _get_s3_client()
    name = bucket or get_s3_bucket()
    try:
        s3.head_bucket(Bucket=name)
    except Exception:
        s3.create_bucket(Bucket=name)
        log_event(_LOG, logging.INFO, "Created LocalStack S3 bucket", bucket=name)
    return name


def put_raw_input(
    bucket: str,
    source_type: str,
    filename: str,
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Persist an ingested raw input object in LocalStack S3 when LOCALSTACK_URL is set."""
    endpoint = get_localstack_url()
    if not endpoint:
        return {"stored": False, "reason": "LOCALSTACK_URL not configured"}

    try:
        s3 = _get_s3_client()
        s3_bucket = ensure_s3_bucket(s3)
        safe_name = filename.replace("/", "_").replace(" ", "_")[:120]
        key = f"{bucket}/{utc_now_iso().replace(':', '')}-{uuid.uuid4().hex[:8]}-{safe_name}"
        s3.put_object(
            Bucket=s3_bucket,
            Key=key,
            Body=raw_bytes,
            Metadata={"bucket": bucket, "source_type": source_type},
        )
        log_event(_LOG, logging.INFO, "Stored raw input in LocalStack S3", s3_bucket=s3_bucket, key=key)
        return {"stored": True, "bucket": s3_bucket, "key": key, "uri": f"s3://{s3_bucket}/{key}"}
    except Exception as exc:
        log_event(_LOG, logging.WARNING, "LocalStack S3 put failed; continuing without S3 archive", error=str(exc))
        return {"stored": False, "reason": str(exc)}


def ensure_dynamodb_table(ddb=None, table_name: str | None = None):
    resource = ddb or _get_dynamodb_resource()
    name = table_name or get_dynamodb_table()
    table = resource.Table(name)
    try:
        table.load()
        return table
    except Exception:
        table = resource.create_table(
            TableName=name,
            KeySchema=[{"AttributeName": "report_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "report_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table.wait_until_exists()
        log_event(_LOG, logging.INFO, "Created LocalStack DynamoDB table", table=name)
        return table


def save_report(report: dict[str, Any]) -> dict[str, Any]:
    """Persist a validation report in LocalStack DynamoDB when LOCALSTACK_URL is set."""
    endpoint = get_localstack_url()
    report_id = report.get("report_id") or f"rpt-{uuid.uuid4().hex[:12]}"
    created_at = report.get("created_at") or utc_now_iso()
    if not endpoint:
        return {"stored": False, "report_id": report_id, "reason": "LOCALSTACK_URL not configured"}

    try:
        table = ensure_dynamodb_table()
        item = {
            "report_id": report_id,
            "created_at": created_at,
            "target": str(report.get("target") or ""),
            "query": str(report.get("query") or ""),
            "route_taken": str(report.get("route_taken") or ""),
            "llm_provider_used": str(report.get("llm_provider_used") or ""),
            "verified_count": len(report.get("verified") or []),
            "conflicts_count": len(report.get("conflicts_or_outdated") or []),
            "missing_count": len(report.get("lacking_or_missing") or []),
            "report_json": json.dumps(report, ensure_ascii=False),
        }
        table.put_item(Item=item)
        log_event(_LOG, logging.INFO, "Saved validation report to LocalStack DynamoDB", report_id=report_id)
        return {"stored": True, "report_id": report_id, "table": table.name}
    except Exception as exc:
        log_event(_LOG, logging.WARNING, "LocalStack DynamoDB save failed; continuing without persistence", error=str(exc))
        return {"stored": False, "report_id": report_id, "reason": str(exc)}


def list_reports(limit: int = 20) -> dict[str, Any]:
    """List saved validation reports from LocalStack DynamoDB (newest first)."""
    endpoint = get_localstack_url()
    if not endpoint:
        return {
            "enabled": False,
            "reports": [],
            "reason": "LOCALSTACK_URL not configured",
        }

    try:
        table = ensure_dynamodb_table()
        resp = table.scan(Limit=max(limit * 2, 50))
        raw_items = resp.get("Items") or []
        raw_items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        reports: list[dict[str, Any]] = []
        for item in raw_items[:limit]:
            full = None
            raw_json = item.get("report_json")
            if isinstance(raw_json, str):
                try:
                    full = json.loads(raw_json)
                except json.JSONDecodeError:
                    full = None
            reports.append(
                {
                    "report_id": item.get("report_id"),
                    "created_at": item.get("created_at"),
                    "target": item.get("target"),
                    "query": item.get("query"),
                    "route_taken": item.get("route_taken"),
                    "llm_provider_used": item.get("llm_provider_used"),
                    "verified_count": int(item.get("verified_count") or 0),
                    "conflicts_count": int(item.get("conflicts_count") or 0),
                    "missing_count": int(item.get("missing_count") or 0),
                    "report": full,
                }
            )
        return {"enabled": True, "reports": reports}
    except Exception as exc:
        log_event(_LOG, logging.WARNING, "LocalStack DynamoDB scan failed", error=str(exc))
        return {"enabled": False, "reports": [], "reason": str(exc)}
