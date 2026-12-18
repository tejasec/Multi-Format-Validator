"""Phase 2 Checkpoint Test: Validation pipeline stages & live Chromium browser worker."""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "worker"))

import ingest  # noqa: E402
import run  # noqa: E402
import shared  # noqa: E402
from stagehand_worker import WorkerHandler  # noqa: E402


class _MockEventPageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        html = (
            "<!doctype html><html><head><title>Winter Hacks 2026 Official</title></head>"
            "<body><h1>Winter Hacks 2026</h1>"
            "<p>Event window: December 17-20, 2026 IST.</p>"
            "<p>Submission deadline: December 20, 2026 at 11:59 PM IST.</p>"
            "<p>No live demo call required.</p>"
            "<a href='https://example.com/rules'>Rules</a></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def log_message(self, fmt, *args):
        pass


def _start_server(handler_cls):
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_stage1_extract_claims_from_target_draft():
    draft = (ROOT / "fixtures" / "target_draft.md").read_text(encoding="utf-8")
    extracted = run.extract_claims_and_fields(draft)
    claims = extracted["claims"]
    assert len(claims) >= 4
    types = {c["type"] for c in claims}
    assert "event_dates" in types
    assert "deadline" in types
    assert "deliverable" in types
    assert "rule" in types
    assert extracted["expected_fields"]["submission_deadline"] is True
    assert extracted["expected_fields"]["submission_timezone"] is False


def test_stage2_reference_check_and_firecrawl_missing_key(monkeypatch):
    ref_text = (ROOT / "fixtures" / "reference_winter_hacks.md").read_text(encoding="utf-8")
    ref_chunks = ingest.extract_chunks("markdown", raw_text=ref_text)
    fake_ref_docs = [
        {
            "id": f"ref-{i}",
            "chunk_id": f"ref-{i}",
            "bucket": "reference",
            "filename": "reference_winter_hacks.md",
            "score": 0.9,
            **c,
        }
        for i, c in enumerate(ref_chunks)
    ]

    # Add an uncovered claim to force FireCrawl fallback path
    target_text = (
        (ROOT / "fixtures" / "target_draft.md").read_text(encoding="utf-8")
        + "\n- Keynote speaker: Ada Lovelace at Quantum Hall\n"
    )
    extraction = run.extract_claims_and_fields(target_text)

    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    monkeypatch.setattr(run, "embed_texts", lambda texts: [[0.1] * 8 for _ in texts])
    monkeypatch.setattr(
        run,
        "search_bucket",
        lambda bucket, q, top_k=4, query_vector=None: [
            d for d in fake_ref_docs
            if run._lexical_overlap(q, d["content"]) >= 0.25
        ][:top_k],
    )

    res = run._check_reference_and_web(extraction, target_text)
    assert shared.ROUTE_LOCAL_DOCS in res["routes"]
    assert shared.ROUTE_FIRECRAWL in res["routes"]
    assert any("FIRECRAWL_API_KEY" in t["detail"] for t in res["action_trace"])
    assert any("18–21" in c["input_value"] or "18-21" in c["input_value"] for c in res["conflicts_or_outdated"])
    assert any("live demo" in c["claim"].lower() for c in res["conflicts_or_outdated"])
    assert any("timezone" in m["missing_field"].lower() or "ist" in m["missing_field"].lower() for m in res["lacking_or_missing"])


def test_stage3_browser_worker_with_native_chromium(monkeypatch):
    page_srv, page_port = _start_server(_MockEventPageHandler)
    worker_srv, worker_port = _start_server(WorkerHandler)
    try:
        # Health check
        h = requests.get(f"http://127.0.0.1:{worker_port}/health", timeout=5).json()
        assert h["status"] == "ok"
        assert h["chromium_exists"] is True
        assert h["chromium_path"] == "/usr/bin/chromium"
        assert h["playwright_available"] is True

        # Invoke via run._run_browser_action
        monkeypatch.setenv("STAGEHAND_WORKER_URL", f"http://127.0.0.1:{worker_port}")
        target_url = f"http://127.0.0.1:{page_port}/"
        result = run._run_browser_action(
            claims=[{"claim": "Submission deadline is December 20, 2026 IST"}],
            target_url=target_url,
            query="Verify Winter Hacks 2026 dates and rules",
        )
        assert result["ok"] is True, result
        assert result["route_taken"] == shared.ROUTE_BROWSER
        assert target_url in result["sources"]
        steps = [t["step"] for t in result["action_trace"]]
        assert "plan" in steps
        assert "navigate" in steps
        assert "extract" in steps
        assert "synthesize" in steps
    finally:
        page_srv.shutdown()
        worker_srv.shutdown()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-s"]))
