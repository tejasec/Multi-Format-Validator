#!/usr/bin/env python3
"""Scheduled / CI drift-check CLI for Multi-Format Validator.

Re-validates a target draft or dynamic URL against the Reference Knowledge Base
and exits non-zero when conflicts or missing items meet --fail-on severity.

Example:
    .venv/bin/python scripts/check_drift.py \
      --query "Validate fixtures/target_draft.md against the Reference Knowledge Base" \
      --fail-on high
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import requests

SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}


def evaluate_exit_code(report: dict[str, Any], fail_on: str) -> int:
    if fail_on == "none":
        return 0
    threshold = SEVERITY_RANK.get(fail_on, 3)
    findings = list(report.get("conflicts_or_outdated") or []) + list(
        report.get("lacking_or_missing") or []
    )
    for item in findings:
        sev = str(item.get("severity") or "low").lower()
        if SEVERITY_RANK.get(sev, 1) >= threshold:
            return 1
    return 0


def run_check(
    api_url: str,
    query: str,
    url: str | None = None,
    domain: str = "auto",
    llm_provider: str = "auto",
    allow_browser_action: bool = False,
    fail_on: str = "high",
    json_output: bool = False,
) -> int:
    payload: dict[str, Any] = {
        "query": query,
        "allow_browser_action": allow_browser_action,
        "domain": domain,
        "llm_provider": llm_provider,
    }
    if url:
        payload["target_url"] = url

    endpoint = f"{api_url.rstrip('/')}/run"
    resp = requests.post(endpoint, json=payload, timeout=120)
    if resp.status_code >= 400:
        print(f"ERROR: {endpoint} returned HTTP {resp.status_code}: {resp.text[:300]}", file=sys.stderr)
        return 2

    report = resp.json()
    if json_output:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        v = len(report.get("verified") or [])
        c = len(report.get("conflicts_or_outdated") or [])
        m = len(report.get("lacking_or_missing") or [])
        print(f"[Multi-Format Validator Drift Check] route={report.get('route_taken')} | verified={v} conflicts={c} missing={m}")
        for item in report.get("conflicts_or_outdated") or []:
            print(f"  CONFLICT [{str(item.get('severity')).upper()}] {item.get('claim')} -> {item.get('official_value')}")
        for item in report.get("lacking_or_missing") or []:
            print(f"  MISSING  [{str(item.get('severity')).upper()}] {item.get('missing_field')} — {item.get('reason')}")

    return evaluate_exit_code(report, fail_on)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Multi-Format Validator drift check and exit non-zero on findings.")
    parser.add_argument("--api-url", default=os.getenv("MULTI_FORMAT_VALIDATOR_API_URL", "http://127.0.0.1:3000"))
    parser.add_argument("--query", required=True, help="Validation instruction or target doc reference")
    parser.add_argument("--url", default=None, help="Optional dynamic registration/event URL")
    parser.add_argument("--domain", default="auto", choices=["auto", "event", "schedule", "policy", "general"])
    parser.add_argument("--llm-provider", default="auto", choices=["auto", "openai", "ollama", "deterministic"])
    parser.add_argument("--allow-browser-action", action="store_true")
    parser.add_argument("--fail-on", default="high", choices=["high", "medium", "low", "none"])
    parser.add_argument("--json", action="store_true", help="Print full JSON report instead of summary")
    args = parser.parse_args()

    return run_check(
        api_url=args.api_url,
        query=args.query,
        url=args.url,
        domain=args.domain,
        llm_provider=args.llm_provider,
        allow_browser_action=args.allow_browser_action,
        fail_on=args.fail_on,
        json_output=args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
