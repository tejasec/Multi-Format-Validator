"""Tests for upgraded Multi-Format Validator features: GET /documents, 3-tier LLM fallback,
domain checks, FireCrawl synthesis, link-rot probe, worker contradictions, and multi-format E2E.
"""

from __future__ import annotations

import base64
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "worker"))

import documents  # noqa: E402
import flow  # noqa: E402
import ingest  # noqa: E402
import run  # noqa: E402
import shared  # noqa: E402


class _LinkTestHandler(BaseHTTPRequestHandler):
    def _handle(self):
        if self.path == "/ok":
            self.send_response(200)
            self.end_headers()
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_HEAD(self):
        self._handle()

    def do_GET(self):
        self._handle()

    def log_message(self, fmt, *args):
        pass


def _start_link_server():
    srv = HTTPServer(("127.0.0.1", 0), _LinkTestHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


def test_documents_handler_validation_and_grouping(monkeypatch):
    resp = documents.lambda_handler({"queryStringParameters": {"bucket": "bad"}}, None)
    assert resp["statusCode"] == 400

    monkeypatch.setattr(
        documents,
        "list_bucket_summaries",
        lambda b: [{"bucket": b, "filename": f"{b}.md", "source_type": "markdown", "chunk_count": 2, "index": f"validator-{b}", "indexed_at": "2026-12-19T00:00:00Z"}],
    )
    resp = documents.lambda_handler({}, None)
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert len(body["reference"]) == 1
    assert len(body["target"]) == 1


def test_documents_handler_opensearch_offline(monkeypatch):
    def _boom(b):
        raise shared.OpenSearchUnavailableError("down")

    monkeypatch.setattr(documents, "list_bucket_summaries", _boom)
    resp = documents.lambda_handler({}, None)
    assert resp["statusCode"] == 503


def test_call_llm_json_fallback_chain(monkeypatch):
    import requests

    monkeypatch.setenv("OPENAI_API_KEY", "sk-invalid-test")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:4b")

    calls: list[str] = []

    def _fake_post(url, **kwargs):
        calls.append(url)
        m = MagicMock()
        if "openai.com" in url:
            m.status_code = 401
            m.text = "Invalid API key"
            return m
        # Ollama succeeds
        m.status_code = 200
        m.json.return_value = {"message": {"content": '{"verified": [], "ok": true}'}}
        return m

    monkeypatch.setattr(requests, "post", _fake_post)
    parsed, provider, err = shared.call_llm_json("sys", "usr", timeout_s=5)
    assert parsed == {"verified": [], "ok": True}
    assert provider.startswith("ollama/")
    assert err and "openai failed" in err
    assert any("openai.com" in u for u in calls)
    assert any("/api/chat" in u for u in calls)


def test_domain_detection_and_missing_fields():
    assert run.detect_domain("Hackathon submission deadline and deliverables") == "event"
    assert run.detect_domain("Day 1 agenda and session schedule") == "schedule"
    assert run.detect_domain("Security compliance policy and procedure") == "policy"

    schedule_missing = run._check_missing_required_fields(
        {"submission_deadline": False}, [], "Day 1 session agenda: 10:00 Keynote", domain="schedule"
    )
    fields = {m["missing_field"].lower() for m in schedule_missing}
    assert "timezone" in fields
    assert any("location" in f for f in fields)

    policy_missing = run._check_missing_required_fields(
        {"submission_deadline": False}, [], "All teams follow the security policy.", domain="policy"
    )
    p_fields = {m["missing_field"].lower() for m in policy_missing}
    assert any("effective date" in f for f in p_fields)


def test_firecrawl_evidence_synthesis(monkeypatch):
    monkeypatch.setattr(run, "call_llm_json", lambda *a, **k: (None, "deterministic", "no llm"))
    uncovered = [{"claim": "Keynote speaker Ada Lovelace at Quantum Hall"}]
    web_hits = [
        {
            "url": "https://example.com/keynote",
            "title": "Keynote Schedule",
            "snippet": "Keynote speaker Ada Lovelace will open Quantum Hall on Dec 17.",
        }
    ]
    v, c = run._synthesize_firecrawl_findings(uncovered, web_hits)
    assert len(v) == 1
    assert v[0]["matched_source"] == "https://example.com/keynote"
    assert 0.0 <= v[0]["confidence"] <= 1.0


def test_link_rot_and_redirect_probe():
    srv, port = _start_link_server()
    try:
        base = f"http://127.0.0.1:{port}"
        v, c, trace = run._check_links_in_target([f"{base}/ok", f"{base}/redirect", f"{base}/missing"])
        assert len(v) == 2
        assert len(c) == 1
        assert c[0]["severity"] == "high"
        assert "404" in c[0]["official_value"]
        assert any("redirected" in t["detail"].lower() for t in trace)
    finally:
        srv.shutdown()


def test_worker_deterministic_contradiction_detection():
    page_result = {
        "ok": True,
        "title": "Official Winter Hacks",
        "text_excerpt": "Official event dates: December 17-20, 2026 IST. There is no live demo or call.",
        "highlights": ["December 17-20, 2026", "IST"],
    }
    claims = [
        {"claim": "Event dates: December 18-21, 2026"},
        {"claim": "Teams must present a live demo call to judges"},
    ]
    res = flow._deterministic_synthesis("https://example.com/official", claims, page_result)
    assert len(res["conflicts_or_outdated"]) == 2
    assert all(x["severity"] == "high" for x in res["conflicts_or_outdated"])


def test_multiformat_extraction_csv_json_docx():
    # CSV
    csv_chunks = ingest.extract_chunks("csv", raw_text="event,dates,timezone\nDemo Day,Dec 20,IST\n")
    assert len(csv_chunks) == 1 and "Demo Day" in csv_chunks[0]["content"]
    # JSON
    json_chunks = ingest.extract_chunks("json", raw_text='{"event":"Demo Day","deadline":"Dec 20 IST"}')
    assert len(json_chunks) == 1 and "Dec 20 IST" in json_chunks[0]["content"]
    # DOCX
    doc = Document()
    doc.add_paragraph("Event dates: December 17-20, 2026 IST")
    buf = io.BytesIO()
    doc.save(buf)
    docx_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    docx_chunks = ingest.extract_chunks("docx", content_b64=docx_b64)
    assert len(docx_chunks) == 1 and "December 17-20" in docx_chunks[0]["content"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-s"]))
