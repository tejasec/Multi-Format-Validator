"""Local companion HTTP worker for CrewAI + Stagehand + Playwright (port 8001).

Usage:
    worker/.venv/bin/python worker/stagehand_worker.py --port 8001
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

WORKER_DIR = Path(__file__).resolve().parent
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from dotenv import load_dotenv

load_dotenv(WORKER_DIR.parent / ".env")

from flow import run_browser_verification  # noqa: E402
from stagehand_tool import get_chromium_path, utc_now_iso  # noqa: E402


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


class WorkerHandler(BaseHTTPRequestHandler):
    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            chromium_path = get_chromium_path()
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "stagehand-browser-worker",
                    "chromium_path": chromium_path,
                    "chromium_exists": Path(chromium_path).exists(),
                    "playwright_available": _has_module("playwright"),
                    "stagehand_available": _has_module("stagehand"),
                    "crewai_available": _has_module("crewai"),
                    "timestamp": utc_now_iso(),
                },
            )
            return
        self._send_json(404, {"error": f"Not found: {self.path}"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/verify":
            self._send_json(404, {"error": f"Not found: {self.path}"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
            body = json.loads(raw_body)
        except Exception as exc:
            self._send_json(400, {"error": f"Invalid JSON body: {exc}"})
            return

        url = (body.get("url") or "").strip()
        if not url:
            self._send_json(400, {"error": "Missing 'url' in request body"})
            return

        result = run_browser_verification(
            url=url,
            claims=body.get("claims") or [],
            query=body.get("query") or "",
        )
        self._send_json(200 if result.get("ok") else 502, result)

    def log_message(self, fmt: str, *args: Any) -> None:
        payload = {
            "ts": utc_now_iso(),
            "level": "INFO",
            "logger": "multi_format_validator.worker.http",
            "message": fmt % args,
        }
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Stagehand / Playwright companion worker")
    parser.add_argument("--host", default=os.getenv("WORKER_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("WORKER_PORT", "8001")))
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), WorkerHandler)
    print(
        json.dumps(
            {
                "ts": utc_now_iso(),
                "level": "INFO",
                "logger": "multi_format_validator.worker.http",
                "message": f"Stagehand worker listening on http://{args.host}:{args.port}",
                "chromium_path": get_chromium_path(),
            }
        ),
        file=sys.stderr,
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
