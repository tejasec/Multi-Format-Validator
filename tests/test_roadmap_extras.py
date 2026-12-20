"""Verification suite for all 7 ROADMAP_EXTRAS.md upgrades."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import check_drift  # noqa: E402
import mcp_server  # noqa: E402
import memory  # noqa: E402
import reports  # noqa: E402
import shared  # noqa: E402
import storage  # noqa: E402


def test_mcp_server_registers_tools():
    tool_mgr = getattr(mcp_server.mcp, "_tool_manager", None)
    assert tool_mgr is not None, "Expected MCPServer _tool_manager"
    names = set(tool_mgr._tools.keys())
    expected = {
        "health_check",
        "list_documents",
        "ingest_document",
        "validate_input",
        "list_reports",
        "list_memory_entities",
    }
    assert expected.issubset(names), f"Missing MCP tools: {expected - names}"


def test_memory_entity_extraction():
    report = {
        "verified": [
            {
                "claim": "Link reachable: https://bit.ly/abc-verify",
                "matched_source": "reference_winter_hacks.md#eligibility",
                "evidence": "Event window: December 17–20, 2026 at 8:00 AM IST.",
                "confidence": 0.95,
            }
        ]
    }
    entities = memory.extract_entities_from_report(report)
    types = {e["entity_type"] for e in entities}
    assert "date_window" in types
    assert "timezone" in types
    assert "url" in types


def test_memory_handler_validation_and_offline(monkeypatch):
    resp = memory.lambda_handler({"queryStringParameters": {"limit": "not-an-int"}}, None)
    assert resp["statusCode"] == 400

    def _boom(limit=50):
        raise shared.OpenSearchUnavailableError("offline")

    monkeypatch.setattr(memory, "list_entities", _boom)
    resp = memory.lambda_handler({}, None)
    assert resp["statusCode"] == 503


def test_llm_provider_override_modes(monkeypatch):
    import requests

    # deterministic skips all network calls
    called = []
    monkeypatch.setattr(requests, "post", lambda *a, **k: called.append(a[0]))
    parsed, provider, note = shared.call_llm_json("sys", "usr", provider_override="deterministic")
    assert parsed is None and provider == "deterministic" and len(called) == 0

    # openai-only must NOT fall back to ollama
    monkeypatch.setenv("OPENAI_API_KEY", "sk-dummy")
    def _fail_openai(url, **kwargs):
        called.append(url)
        m = MagicMock()
        m.status_code = 429
        m.text = "no quota"
        return m

    monkeypatch.setattr(requests, "post", _fail_openai)
    parsed, provider, note = shared.call_llm_json("sys", "usr", provider_override="openai")
    assert parsed is None and provider == "deterministic"
    assert all("openai.com" in u for u in called)
    assert not any("/api/chat" in u for u in called)

    # ollama-only passes model override
    called.clear()
    seen_payloads = []
    def _ok_ollama(url, **kwargs):
        called.append(url)
        seen_payloads.append(kwargs.get("json"))
        m = MagicMock()
        m.status_code = 200
        m.json.return_value = {"message": {"content": '{"ok": true}'}}
        return m

    monkeypatch.setattr(requests, "post", _ok_ollama)
    parsed, provider, _ = shared.call_llm_json(
        "sys", "usr", provider_override="ollama", ollama_model_override="gemma4:12b"
    )
    assert parsed == {"ok": True}
    assert provider == "ollama/gemma4:12b"
    assert seen_payloads[0]["model"] == "gemma4:12b"


def test_storage_graceful_noop_when_unset(monkeypatch):
    monkeypatch.delenv("LOCALSTACK_URL", raising=False)
    s3_res = storage.put_raw_input("reference", "markdown", "test.md", b"# Hi")
    assert s3_res["stored"] is False
    ddb_res = storage.save_report({"target": "test.md", "verified": []})
    assert ddb_res["stored"] is False
    listed = storage.list_reports()
    assert listed["enabled"] is False and listed["reports"] == []


def test_reports_handler_validation_and_disabled(monkeypatch):
    monkeypatch.delenv("LOCALSTACK_URL", raising=False)
    bad = reports.lambda_handler({"queryStringParameters": {"limit": "abc"}}, None)
    assert bad["statusCode"] == 400
    ok = reports.lambda_handler({}, None)
    assert ok["statusCode"] == 200
    body = json.loads(ok["body"])
    assert body["enabled"] is False


def test_drift_check_exit_codes():
    clean = {"conflicts_or_outdated": [], "lacking_or_missing": []}
    high_conflict = {"conflicts_or_outdated": [{"severity": "high"}], "lacking_or_missing": []}
    med_missing = {"conflicts_or_outdated": [], "lacking_or_missing": [{"severity": "medium"}]}

    assert check_drift.evaluate_exit_code(clean, "low") == 0
    assert check_drift.evaluate_exit_code(high_conflict, "high") == 1
    assert check_drift.evaluate_exit_code(med_missing, "high") == 0
    assert check_drift.evaluate_exit_code(med_missing, "medium") == 1
    assert check_drift.evaluate_exit_code(high_conflict, "none") == 0


def test_live_localstack_s3_and_dynamodb_roundtrip(monkeypatch):
    import requests

    try:
        r = requests.get("http://127.0.0.1:4566/_localstack/health", timeout=1.5)
        if r.status_code != 200:
            pytest.skip("LocalStack not healthy on :4566")
    except Exception:
        pytest.skip("LocalStack not running on :4566")

    monkeypatch.setenv("LOCALSTACK_URL", "http://127.0.0.1:4566")
    monkeypatch.setenv("LOCALSTACK_S3_BUCKET", "multi-format-validator-inputs-test")
    monkeypatch.setenv("LOCALSTACK_DYNAMODB_TABLE", "multi-format-validator-reports-test")

    put_res = storage.put_raw_input("reference", "markdown", "probe.md", b"# LocalStack Probe")
    assert put_res["stored"] is True, put_res
    assert put_res["uri"].startswith("s3://multi-format-validator-inputs-test/")

    sample_report = {
        "report_id": "rpt-live-test",
        "created_at": "2026-12-19T10:00:00Z",
        "target": "target_draft.md",
        "query": "Verify LocalStack persistence",
        "route_taken": "Local Docs",
        "llm_provider_used": "deterministic",
        "verified": [{"claim": "Test claim", "matched_source": "probe.md", "evidence": "ok", "confidence": 0.9}],
        "conflicts_or_outdated": [],
        "lacking_or_missing": [],
    }
    save_res = storage.save_report(sample_report)
    assert save_res["stored"] is True, save_res

    listed = storage.list_reports(limit=10)
    assert listed["enabled"] is True
    assert any(item["report_id"] == "rpt-live-test" for item in listed["reports"])


def test_custom_openai_compatible_base_url_and_prune_key(monkeypatch):
    import requests

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("PRUNE_API_KEY", "prune_test_dummy")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.withprune.com/v1/")
    monkeypatch.setenv("OPENAI_MODEL", "gemini-2.5-flash")

    seen_calls = []

    def _fake_post(url, headers=None, json=None, timeout=None):
        seen_calls.append({"url": url, "auth": (headers or {}).get("Authorization"), "json": dict(json or {})})
        m = MagicMock()
        if len(seen_calls) == 1:
            # Simulate a provider rejecting response_format
            m.status_code = 400
            m.text = "Unsupported parameter: response_format"
            return m
        m.status_code = 200
        m.json.return_value = {
            "choices": [{"message": {"content": '{"verified": true}'}}],
            "prune_metadata": {"cache_hit": False},
        }
        return m

    monkeypatch.setattr(requests, "post", _fake_post)
    parsed, provider, err = shared.call_llm_json("sys", "usr", provider_override="openai")
    assert parsed == {"verified": True}
    assert provider == "openai/gemini-2.5-flash"
    assert err is None
    assert len(seen_calls) == 2
    assert seen_calls[0]["url"] == "https://api.withprune.com/v1/chat/completions"
    assert seen_calls[0]["auth"] == "Bearer prune_test_dummy"
    assert seen_calls[0]["json"]["model"] == "gemini-2.5-flash"
    assert "response_format" in seen_calls[0]["json"]
    assert "response_format" not in seen_calls[1]["json"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-s"]))
