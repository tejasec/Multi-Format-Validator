"""Phase 3 Golden Fixture E2E Test — verifies all 7 assertions from Validation_Spec.md §4.5.

Runs against live OpenSearch + SAM Local API when available.
When OpenSearch/Docker is offline, runs full pipeline contract verification using an explicit
in-memory vector store (using real FastEmbed embeddings) + live Playwright Chromium worker.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "worker"))

import ingest  # noqa: E402
import run  # noqa: E402
import shared  # noqa: E402
from stagehand_worker import WorkerHandler  # noqa: E402

ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class _MockRegistrationPortal(BaseHTTPRequestHandler):
    def do_GET(self):
        html = (
            "<!doctype html><html><head><title>Winter Hacks 2026 Registration</title></head>"
            "<body><h1>Winter Hacks 2026</h1>"
            "<p>Official Dates: December 17-20, 2026 IST.</p>"
            "<p>Submissions close Sunday, December 20, 2026 at 11:59 PM IST.</p>"
            "<p>There is no live demo or call.</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def log_message(self, fmt, *args):
        pass


class _InMemoryOpenSearchClient:
    """Explicit test double used only when live OpenSearch is unreachable."""

    def __init__(self, store: dict[str, list[dict[str, Any]]]):
        self.store = store
        self.indices = self

    def ping(self) -> bool:
        return True

    def exists(self, index: str) -> bool:
        return index in self.store

    def create(self, index: str, body: dict | None = None) -> dict:
        self.store.setdefault(index, [])
        return {"acknowledged": True}

    def index(self, index: str, id: str, body: dict) -> dict:
        docs = self.store.setdefault(index, [])
        docs[:] = [d for d in docs if d["id"] != id]
        docs.append({"id": id, **body})
        return {"_id": id, "result": "created"}

    def refresh(self, index: str) -> dict:
        return {"_shards": {"successful": 1}}


def _start_server(handler_cls):
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, port


def _assert_validation_spec(
    ref_resp: dict[str, Any],
    tgt_resp: dict[str, Any],
    report: dict[str, Any],
    target_url: str,
) -> None:
    # Assertion 1: ingest responses
    for resp, expected_bucket in ((ref_resp, "reference"), (tgt_resp, "target")):
        assert resp["status"] == "indexed"
        assert resp["bucket"] == expected_bucket
        assert resp["chunks_extracted"] > 0

    # Assertion 2: required report keys
    for key in ("route_taken", "verified", "conflicts_or_outdated", "lacking_or_missing", "action_trace"):
        assert key in report, f"Missing key '{key}' in report: {report}"

    # Assertion 3: December 18–21 conflict & live demo call conflict
    conflict_blob = json.dumps(report["conflicts_or_outdated"], ensure_ascii=False).lower()
    assert ("18–21" in conflict_blob or "18-21" in conflict_blob), (
        f"Expected December 18–21 conflict, got: {report['conflicts_or_outdated']}"
    )
    assert "live demo" in conflict_blob, (
        f"Expected live demo call conflict, got: {report['conflicts_or_outdated']}"
    )

    # Assertion 4: missing timezone / IST
    missing_blob = json.dumps(report["lacking_or_missing"], ensure_ascii=False).lower()
    assert "timezone" in missing_blob or "ist" in missing_blob, (
        f"Expected missing timezone/IST finding, got: {report['lacking_or_missing']}"
    )

    # Assertion 5: verified schema & confidence bounds
    assert len(report["verified"]) > 0
    for item in report["verified"]:
        assert item["claim"]
        assert item["matched_source"]
        assert item["evidence"]
        assert 0.0 <= float(item["confidence"]) <= 1.0

    # Assertion 6: conflicts severity enum & source citation
    for item in report["conflicts_or_outdated"]:
        assert item["severity"] in {"high", "medium", "low"}
        assert item["source"]

    # Assertion 7: Stagehand Browser Action + navigate trace with URL & ISO timestamp
    assert "Stagehand Browser Action" in report["route_taken"], report["route_taken"]
    nav_steps = [t for t in report["action_trace"] if t.get("step") == "navigate"]
    assert len(nav_steps) >= 1, report["action_trace"]
    assert any(t.get("url") == target_url and ISO_UTC_RE.match(t.get("timestamp", "")) for t in nav_steps), nav_steps


def test_golden_fixture_e2e(monkeypatch):
    ref_text = (ROOT / "fixtures" / "reference_winter_hacks.md").read_text(encoding="utf-8")
    tgt_text = (ROOT / "fixtures" / "target_draft.md").read_text(encoding="utf-8")

    # Always spin up a real local registration page + real Playwright Chromium worker
    page_srv, page_port = _start_server(_MockRegistrationPortal)
    worker_srv, worker_port = _start_server(WorkerHandler)
    target_url = f"http://127.0.0.1:{page_port}/register"
    monkeypatch.setenv("STAGEHAND_WORKER_URL", f"http://127.0.0.1:{worker_port}")

    try:
        # Check if live OpenSearch is reachable; if so, test live OpenSearch!
        os_health = shared.check_opensearch_health()
        sam_url = os.getenv("SAM_API_URL", "http://127.0.0.1:3000")
        sam_live = False
        try:
            sam_live = requests.get(f"{sam_url}/health", timeout=1.5).status_code == 200
        except Exception:
            sam_live = False

        if sam_live and os_health["reachable"]:
            r1 = requests.post(
                f"{sam_url}/ingest",
                json={"bucket": "reference", "source_type": "markdown", "filename": "reference_winter_hacks.md", "raw_text": ref_text},
                timeout=60,
            )
            r2 = requests.post(
                f"{sam_url}/ingest",
                json={"bucket": "target", "source_type": "markdown", "filename": "target_draft.md", "raw_text": tgt_text},
                timeout=60,
            )
            r3 = requests.post(
                f"{sam_url}/run",
                json={
                    "query": "Validate fixtures/target_draft.md against the Reference Knowledge Base",
                    "allow_browser_action": True,
                    "target_url": target_url,
                },
                timeout=90,
            )
            assert r1.status_code == 200, r1.text
            assert r2.status_code == 200, r2.text
            assert r3.status_code == 200, r3.text
            ref_resp, tgt_resp, report = r1.json(), r2.json(), r3.json()
            print("\n[MODE] LIVE SAM + LIVE OPENSEARCH + LIVE CHROMIUM WORKER")
        else:
            if not os_health["reachable"]:
                store: dict[str, list[dict[str, Any]]] = {}
                fake_client = _InMemoryOpenSearchClient(store)
                monkeypatch.setattr(ingest, "get_opensearch_client", lambda: fake_client)

                def _mem_search(bucket: str, query_text: str, top_k: int = 4, query_vector=None):
                    idx = shared.get_index_name(bucket)
                    docs = store.get(idx, [])
                    scored = []
                    for d in docs:
                        sim = shared.cosine_similarity(query_vector or [], d.get("embedding") or [])
                        clean = {k: v for k, v in d.items() if k != "embedding"}
                        scored.append({"score": round(sim, 4), **clean})
                    scored.sort(key=lambda x: x["score"], reverse=True)
                    return scored[:top_k]

                def _mem_fetch(bucket: str, doc_id: str | None = None, limit: int = 100):
                    idx = shared.get_index_name(bucket)
                    docs = store.get(idx, [])
                    if doc_id:
                        docs = [d for d in docs if doc_id in {d.get("id"), d.get("chunk_id"), d.get("filename")}]
                    return [{k: v for k, v in d.items() if k != "embedding"} for d in docs[:limit]]

                monkeypatch.setattr(run, "search_bucket", _mem_search)
                monkeypatch.setattr(run, "fetch_bucket_documents", _mem_fetch)
                print(
                    "\n[MODE] HANDLER E2E + REAL FASTEMBED + IN-MEMORY OPENSEARCH DOUBLE + LIVE CHROMIUM WORKER "
                    f"(live OpenSearch unreachable at {os_health['url']})"
                )
            else:
                print("\n[MODE] HANDLER E2E + LIVE OPENSEARCH + REAL FASTEMBED + LIVE CHROMIUM WORKER")

            r1 = ingest.lambda_handler(
                {
                    "body": json.dumps(
                        {
                            "bucket": "reference",
                            "source_type": "markdown",
                            "filename": "reference_winter_hacks.md",
                            "raw_text": ref_text,
                        }
                    )
                },
                None,
            )
            r2 = ingest.lambda_handler(
                {
                    "body": json.dumps(
                        {
                            "bucket": "target",
                            "source_type": "markdown",
                            "filename": "target_draft.md",
                            "raw_text": tgt_text,
                        }
                    )
                },
                None,
            )
            r3 = run.lambda_handler(
                {
                    "body": json.dumps(
                        {
                            "query": "Validate fixtures/target_draft.md against the Reference Knowledge Base",
                            "allow_browser_action": True,
                            "target_url": target_url,
                        }
                    )
                },
                None,
            )
            assert r1["statusCode"] == 200, r1["body"]
            assert r2["statusCode"] == 200, r2["body"]
            assert r3["statusCode"] == 200, r3["body"]
            ref_resp = json.loads(r1["body"])
            tgt_resp = json.loads(r2["body"])
            report = json.loads(r3["body"])

        print(json.dumps(report, indent=2, ensure_ascii=False))
        _assert_validation_spec(ref_resp, tgt_resp, report, target_url)
    finally:
        page_srv.shutdown()
        worker_srv.shutdown()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-s"]))
