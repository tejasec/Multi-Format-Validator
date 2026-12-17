import base64
import io
import json
import os
from pypdf import PdfReader


def _extract_text_from_pdf(pdf_bytes: bytes) -> list[dict]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    chunks = []
    for page_num, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            chunks.append({"page": page_num, "content": text})
    return chunks


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body") or "{}")
        filename = body.get("filename", "document.pdf")
        file_b64 = body.get("file_base64")

        if not file_b64:
            return {
                "statusCode": 400,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"error": "Missing 'file_base64' in request body"}),
            }

        pdf_bytes = base64.b64decode(file_b64)
        chunks = _extract_text_from_pdf(pdf_bytes)

        # TODO (Day 2): Generate embeddings with FastEmbed (BAAI/bge-large-en-v1.5)
        # and index chunks into OpenSearch at os.getenv("OPENSEARCH_URL")
        # or a local Milvus / LocalStack S3 store.

        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "status": "indexed",
                "filename": filename,
                "chunks_extracted": len(chunks),
                "opensearch_target": os.getenv("OPENSEARCH_URL"),
            }),
        }
    except Exception as exc:
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": str(exc)}),
        }
