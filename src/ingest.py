"""POST /ingest handler — multi-format parser, FastEmbed embeddings, two-bucket OpenSearch indexer."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import logging
import re
from typing import Any

from docx import Document
from pypdf import PdfReader
from shared import (
    VALID_BUCKETS,
    VALID_SOURCE_TYPES,
    FireCrawlUnavailableError,
    OpenSearchUnavailableError,
    embed_texts,
    ensure_index,
    firecrawl_scrape_markdown,
    get_embedding_model_name,
    get_index_name,
    get_logger,
    get_opensearch_client,
    get_opensearch_url,
    json_response,
    log_event,
    slugify,
    utc_now_iso,
)

logger = get_logger("multi_format_validator.ingest")

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")


def _decode_text(content_b64: str | None, raw_text: str | None) -> str:
    if raw_text is not None and raw_text != "":
        return raw_text
    if content_b64:
        return base64.b64decode(content_b64).decode("utf-8", errors="replace")
    return ""


def _chunk_markdown_or_text(text: str) -> list[dict[str, Any]]:
    """Split text/markdown into clean blocks while preserving the nearest heading anchor."""
    chunks: list[dict[str, Any]] = []
    current_heading = ""
    blocks = re.split(r"\n\s*\n", text.strip())
    section_counts: dict[str, int] = {}

    for i, block in enumerate(blocks, start=1):
        cleaned = block.strip()
        if not cleaned:
            continue
        lines = cleaned.splitlines()
        heading_match = _HEADING_RE.match(lines[0])
        if heading_match:
            current_heading = heading_match.group(2).strip()

        if current_heading:
            base_slug = slugify(current_heading)
            section_counts[base_slug] = section_counts.get(base_slug, 0) + 1
            count = section_counts[base_slug]
            section_id = base_slug if count == 1 else f"{base_slug}_{count}"
        else:
            section_id = f"section_{i}"

        chunks.append(
            {
                "section": section_id,
                "heading": current_heading,
                "content": cleaned,
            }
        )
    return chunks


def extract_chunks(
    source_type: str,
    content_b64: str | None = None,
    raw_text: str | None = None,
) -> list[dict[str, Any]]:
    """Parse supported source formats into structured text chunks."""
    norm_type = (source_type or "text").strip().lower()
    if norm_type == "md":
        norm_type = "markdown"

    if norm_type in {"text", "markdown"}:
        text = _decode_text(content_b64, raw_text)
        return _chunk_markdown_or_text(text)

    if norm_type == "pdf":
        raw_bytes = base64.b64decode(content_b64 or "")
        reader = PdfReader(io.BytesIO(raw_bytes))
        chunks = []
        for i, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                chunks.append({"section": f"page_{i}", "heading": f"Page {i}", "content": text})
        return chunks

    if norm_type == "docx":
        raw_bytes = base64.b64decode(content_b64 or "")
        doc = Document(io.BytesIO(raw_bytes))
        chunks = []
        for i, para in enumerate(doc.paragraphs, start=1):
            text = para.text.strip()
            if text:
                chunks.append(
                    {"section": f"paragraph_{i}", "heading": "", "content": text}
                )
        for t_idx, table in enumerate(doc.tables, start=1):
            rows_text = [
                " | ".join(cell.text.strip() for cell in row.cells)
                for row in table.rows
                if any(cell.text.strip() for cell in row.cells)
            ]
            if rows_text:
                chunks.append(
                    {
                        "section": f"table_{t_idx}",
                        "heading": f"Table {t_idx}",
                        "content": "\n".join(rows_text),
                    }
                )
        return chunks

    if norm_type == "csv":
        text = _decode_text(content_b64, raw_text)
        rows = list(csv.DictReader(io.StringIO(text)))
        return [
            {
                "section": f"row_{i}",
                "heading": f"Row {i}",
                "content": json.dumps(row, ensure_ascii=False),
            }
            for i, row in enumerate(rows, start=1)
        ]

    if norm_type == "json":
        text = _decode_text(content_b64, raw_text)
        data = json.loads(text)
        items = data if isinstance(data, list) else [data]
        return [
            {
                "section": f"item_{i}",
                "heading": f"Item {i}",
                "content": json.dumps(item, ensure_ascii=False),
            }
            for i, item in enumerate(items, start=1)
        ]

    raise ValueError(
        f"Unsupported source_type: '{source_type}'. Allowed: {sorted(VALID_SOURCE_TYPES)}"
    )


def _index_chunks_in_opensearch(
    bucket: str,
    source_type: str,
    filename: str,
    chunks: list[dict[str, Any]],
    embeddings: list[list[float]],
    source_url: str | None = None,
) -> tuple[str, list[str]]:
    index_name = get_index_name(bucket)
    embedding_dim = len(embeddings[0]) if embeddings else 1024
    client = get_opensearch_client()
    ensure_index(client, index_name, embedding_dim)

    now = utc_now_iso()
    doc_ids: list[str] = []
    for i, (chunk, vector) in enumerate(zip(chunks, embeddings), start=1):
        section = chunk.get("section") or f"chunk_{i}"
        digest = hashlib.sha256(
            f"{bucket}:{filename}:{section}:{chunk['content']}".encode("utf-8")
        ).hexdigest()[:12]
        chunk_id = f"{slugify(filename, 32)}#{section}-{digest}"
        doc = {
            "chunk_id": chunk_id,
            "bucket": bucket,
            "source_type": source_type,
            "filename": filename,
            "source_url": source_url or "",
            "section": section,
            "heading": chunk.get("heading") or "",
            "content": chunk["content"],
            "embedding": vector,
            "indexed_at": now,
        }
        client.index(index=index_name, id=chunk_id, body=doc)
        doc_ids.append(chunk_id)

    client.indices.refresh(index=index_name)
    log_event(
        logger,
        logging.INFO,
        "Indexed chunks into OpenSearch",
        bucket=bucket,
        index=index_name,
        filename=filename,
        chunks_indexed=len(doc_ids),
    )
    return index_name, doc_ids


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError as exc:
        return json_response(400, {"error": f"Invalid JSON body: {exc}"})

    try:
        bucket = (body.get("bucket") or "").strip().lower()
        if bucket not in VALID_BUCKETS:
            return json_response(
                400,
                {"error": f"'bucket' must be one of {sorted(VALID_BUCKETS)}"},
            )

        raw_source_type = (body.get("source_type") or "").strip().lower()
        if raw_source_type == "md":
            raw_source_type = "markdown"
        if raw_source_type not in VALID_SOURCE_TYPES:
            return json_response(
                400,
                {
                    "error": (
                        f"Unsupported 'source_type': '{raw_source_type}'. "
                        f"Must be one of {sorted(VALID_SOURCE_TYPES)}"
                    )
                },
            )

        # Accept both canonical file_base64 and legacy content_b64
        content_b64 = body.get("file_base64") or body.get("content_b64")
        raw_text = body.get("raw_text")
        source_url = (body.get("url") or "").strip() or None
        source_type = raw_source_type
        filename = (body.get("filename") or "").strip() or source_url or f"{source_type}-input"

        log_event(
            logger,
            logging.INFO,
            "Ingest request received",
            bucket=bucket,
            source_type=source_type,
            filename=filename,
            has_file_base64=bool(content_b64),
            has_raw_text=bool(raw_text),
            has_url=bool(source_url),
        )

        if source_type == "url":
            target_url = source_url or (raw_text or "").strip()
            if not target_url:
                return json_response(400, {"error": "Missing 'url' for source_type 'url'"})
            source_url = target_url
            if not body.get("filename"):
                filename = target_url
            raw_text = firecrawl_scrape_markdown(target_url)
            content_b64 = None
            source_type = "markdown"
        elif not content_b64 and not raw_text:
            return json_response(
                400,
                {"error": "Missing 'file_base64' (or 'content_b64') / 'raw_text' in request body"},
            )

        chunks = extract_chunks(source_type, content_b64=content_b64, raw_text=raw_text)
        if not chunks:
            return json_response(
                400,
                {"error": f"No extractable text chunks found for '{filename}' ({source_type})"},
            )

        # Verify OpenSearch reachability before spending time/memory computing embeddings
        client = get_opensearch_client()
        try:
            reachable = bool(client.ping())
        except Exception as exc:
            raise OpenSearchUnavailableError(
                f"Cannot connect to OpenSearch at {get_opensearch_url()}: {exc}. "
                "Start local OpenSearch with: docker compose up -d"
            ) from exc
        if not reachable:
            raise OpenSearchUnavailableError(
                f"Cannot connect to OpenSearch at {get_opensearch_url()}. "
                "Start local OpenSearch with: docker compose up -d"
            )

        texts = [c["content"] for c in chunks]
        embeddings = embed_texts(texts)
        index_name, doc_ids = _index_chunks_in_opensearch(
            bucket=bucket,
            source_type=source_type,
            filename=filename,
            chunks=chunks,
            embeddings=embeddings,
            source_url=source_url,
        )

        # Optional LocalStack S3 raw-input archive (graceful no-op when unset)
        from storage import put_raw_input

        raw_bytes = (
            base64.b64decode(content_b64)
            if content_b64
            else (raw_text or "").encode("utf-8")
        )
        s3_result = put_raw_input(bucket=bucket, source_type=source_type, filename=filename, raw_bytes=raw_bytes)

        return json_response(
            200,
            {
                "status": "indexed",
                "bucket": bucket,
                "source_type": source_type,
                "filename": filename,
                "chunks_extracted": len(chunks),
                "chunks_indexed": len(doc_ids),
                "embedding_model": get_embedding_model_name(),
                "embedding_dim": len(embeddings[0]) if embeddings else 0,
                "opensearch_index": index_name,
                "opensearch_target": get_opensearch_url(),
                "doc_ids": doc_ids,
                "s3_archive": s3_result,
            },
        )
    except FireCrawlUnavailableError as exc:
        log_event(logger, logging.ERROR, "FireCrawl URL ingest failed", error=str(exc))
        return json_response(502, {"error": str(exc)})
    except OpenSearchUnavailableError as exc:
        log_event(logger, logging.ERROR, "OpenSearch unavailable during ingest", error=str(exc))
        return json_response(503, {"error": str(exc), "opensearch_url": get_opensearch_url()})
    except (ValueError, json.JSONDecodeError) as exc:
        log_event(logger, logging.WARNING, "Invalid ingest payload", error=str(exc))
        return json_response(400, {"error": str(exc)})
    except Exception as exc:
        log_event(logger, logging.ERROR, "Unexpected ingest failure", error=str(exc))
        return json_response(500, {"error": str(exc)})
