"""Phase 1 Checkpoint Test: Multi-format ingestion, FastEmbed, and two-bucket OpenSearch."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
from pathlib import Path

import pytest
from docx import Document
from pypdf import PdfWriter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import ingest  # noqa: E402
import shared  # noqa: E402


def _make_docx_b64(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> str:
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table_rows:
        table = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for r_idx, row in enumerate(table_rows):
            for c_idx, val in enumerate(row):
                table.cell(r_idx, c_idx).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_minimal_pdf_b64(text: str) -> str:
    """Create a valid single-page PDF containing extractable ASCII text."""
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return base64.b64encode(bytes(out)).decode("ascii")


def _invoke_ingest(payload: dict) -> tuple[int, dict]:
    resp = ingest.lambda_handler({"body": json.dumps(payload)}, None)
    return resp["statusCode"], json.loads(resp["body"])


def test_extract_chunks_all_formats():
    # text
    text_chunks = ingest.extract_chunks("text", raw_text="Block one\n\nBlock two")
    assert len(text_chunks) == 2

    # markdown (and md alias) preserves heading anchors
    md_text = (ROOT / "fixtures" / "reference_winter_hacks.md").read_text(encoding="utf-8")
    md_chunks = ingest.extract_chunks("md", raw_text=md_text)
    assert len(md_chunks) >= 3
    assert any(c["heading"] == "Event Window" for c in md_chunks)

    # csv
    csv_chunks = ingest.extract_chunks("csv", raw_text="event,date\nWinter Hacks,2026-12-17\n")
    assert len(csv_chunks) == 1
    assert "Winter Hacks" in csv_chunks[0]["content"]

    # json
    json_chunks = ingest.extract_chunks(
        "json",
        raw_text=json.dumps([{"name": "Deadline", "value": "Dec 20 IST"}, {"name": "Team", "value": "1-4"}]),
    )
    assert len(json_chunks) == 2

    # docx (paragraphs + table)
    docx_b64 = _make_docx_b64(
        ["Official Winter Hacks Brief", "Event runs Dec 17-20, 2026 IST."],
        [["Rule", "Value"], ["Live Demo", "No"]],
    )
    docx_chunks = ingest.extract_chunks("docx", content_b64=docx_b64)
    assert len(docx_chunks) == 3
    assert any(c["section"] == "table_1" for c in docx_chunks)

    # pdf
    pdf_b64 = _make_minimal_pdf_b64("Winter Hacks 2026 runs Dec 17 to Dec 20 IST")
    pdf_chunks = ingest.extract_chunks("pdf", content_b64=pdf_b64)
    assert len(pdf_chunks) == 1
    assert "Dec 17" in pdf_chunks[0]["content"]


def test_ingest_validation_errors():
    code, body = _invoke_ingest({"bucket": "invalid", "source_type": "text", "raw_text": "hi"})
    assert code == 400 and "bucket" in body["error"]

    code, body = _invoke_ingest({"bucket": "reference", "source_type": "xml", "raw_text": "<x/>"})
    assert code == 400 and "source_type" in body["error"]

    code, body = _invoke_ingest({"bucket": "reference", "source_type": "markdown"})
    assert code == 400

    code, body = _invoke_ingest({"bucket": "reference", "source_type": "url"})
    assert code == 400 and "url" in body["error"]


def test_ingest_url_missing_firecrawl_key_explicit_error(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    code, body = _invoke_ingest(
        {"bucket": "reference", "source_type": "url", "url": "https://example.com"}
    )
    assert code == 502
    assert "FIRECRAWL_API_KEY" in body["error"]


def test_fastembed_bge_large_vector():
    if os.getenv("SKIP_FASTEMBED_DOWNLOAD") == "1":
        pytest.skip("SKIP_FASTEMBED_DOWNLOAD=1")
    vecs = shared.embed_texts(["Event window: December 17-20, 2026 IST."])
    assert len(vecs) == 1
    assert len(vecs[0]) == 1024


def test_checkpoint1_opensearch_roundtrip():
    health = shared.check_opensearch_health()
    md_text = (ROOT / "fixtures" / "reference_winter_hacks.md").read_text(encoding="utf-8")
    payload = {
        "bucket": "reference",
        "source_type": "markdown",
        "filename": "reference_winter_hacks.md",
        "raw_text": md_text,
    }

    if not health["reachable"]:
        code, body = _invoke_ingest(payload)
        assert code == 503
        assert "OpenSearch" in body["error"] or "Cannot connect" in body["error"]
        pytest.skip(f"Live OpenSearch not running at {health['url']}: {health.get('error')}")

    code, body = _invoke_ingest(payload)
    assert code == 200, body
    assert body["status"] == "indexed"
    assert body["bucket"] == "reference"
    assert body["source_type"] == "markdown"
    assert body["chunks_extracted"] > 0
    assert body["opensearch_index"] == shared.get_index_name("reference")

    docs = shared.fetch_bucket_documents("reference", limit=20)
    assert any(d.get("filename") == "reference_winter_hacks.md" for d in docs)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-s"]))
