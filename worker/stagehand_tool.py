"""Playwright & Stagehand browser tool configured for Arch Linux native Chromium.

Mandatory environment rule: never download bundled Playwright browsers.
Always launch Chromium with executable_path="/usr/bin/chromium" (or PLAYWRIGHT_EXECUTABLE_PATH).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_CHROMIUM_PATH = "/usr/bin/chromium"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_chromium_path() -> str:
    return os.getenv("PLAYWRIGHT_EXECUTABLE_PATH", DEFAULT_CHROMIUM_PATH)


def _log(level: str, message: str, **fields: Any) -> None:
    payload = {"ts": utc_now_iso(), "level": level, "logger": "multi_format_validator.worker.browser", "message": message, **fields}
    print(json.dumps(payload, ensure_ascii=False), file=sys.stderr, flush=True)


_DATE_HINT_RE = re.compile(
    r"\b(?:\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:[–-]\d{1,2})?,?\s*\d{4}"
    r"|deadline|submission|register|registration|IST|UTC|EST|PST)\b",
    re.IGNORECASE,
)


def inspect_live_page(url: str, query: str = "", timeout_ms: int = 25000) -> dict[str, Any]:
    """Open a URL with native system Chromium via Playwright and extract live page content."""
    chromium_path = get_chromium_path()
    trace: list[dict[str, Any]] = []

    if not Path(chromium_path).exists():
        msg = f"System Chromium not found at {chromium_path}. Install with: sudo pacman -S chromium"
        _log("ERROR", msg, url=url, chromium_path=chromium_path)
        trace.append({"step": "navigate", "url": url, "detail": msg, "timestamp": utc_now_iso()})
        return {
            "ok": False,
            "engine": "playwright",
            "url": url,
            "error": msg,
            "title": "",
            "text_excerpt": "",
            "highlights": [],
            "links": [],
            "action_trace": trace,
        }

    from playwright.sync_api import sync_playwright

    _log("INFO", "Launching Playwright with system Chromium", url=url, executable_path=chromium_path)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chromium_path, headless=True)
            context = browser.new_context(
                user_agent="Multi-Format-Validator/1.0 (+WinterHacks2026)"
            )
            page = context.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            status_code = resp.status if resp else None
            title = (page.title() or "").strip()
            trace.append(
                {
                    "step": "navigate",
                    "url": page.url or url,
                    "detail": f"Opened live page (HTTP {status_code}) via system Chromium ({chromium_path})",
                    "timestamp": utc_now_iso(),
                }
            )

            body_text = (page.inner_text("body") or "").strip()
            body_text = re.sub(r"\s+", " ", body_text)
            excerpt = body_text[:3000]

            raw_links = page.eval_on_selector_all(
                "a[href]",
                "els => els.slice(0, 15).map(e => ({text: (e.innerText||'').trim(), href: e.href}))",
            )
            highlights = [
                m.group(0) for m in list(_DATE_HINT_RE.finditer(excerpt))[:12]
            ]

            trace.append(
                {
                    "step": "extract",
                    "url": page.url or url,
                    "detail": (
                        f"Extracted title='{title[:80]}', {len(body_text)} chars, "
                        f"{len(highlights)} date/deadline cues, {len(raw_links)} links"
                    ),
                    "timestamp": utc_now_iso(),
                }
            )
            browser.close()

            return {
                "ok": True,
                "engine": "playwright",
                "url": page.url or url,
                "status_code": status_code,
                "title": title,
                "text_excerpt": excerpt,
                "highlights": highlights,
                "links": raw_links,
                "action_trace": trace,
            }
    except Exception as exc:
        err = f"Playwright navigation failed for {url}: {exc}"
        _log("ERROR", err, url=url)
        trace.append({"step": "navigate", "url": url, "detail": err, "timestamp": utc_now_iso()})
        return {
            "ok": False,
            "engine": "playwright",
            "url": url,
            "error": err,
            "title": "",
            "text_excerpt": "",
            "highlights": [],
            "links": [],
            "action_trace": trace,
        }


def run_browser_extract(url: str, instruction: str) -> dict[str, Any]:
    """Use Stagehand if cloud LLM/Browserbase config is set, else Playwright native Chromium."""
    has_stagehand_key = bool(
        (os.getenv("OPENAI_API_KEY") or os.getenv("MODEL_API_KEY") or "").strip()
    )
    if has_stagehand_key:
        try:
            import stagehand  # noqa: F401

            _log(
                "INFO",
                "Stagehand package detected; attempting local Stagehand extraction",
                url=url,
            )
            # Stagehand v4 local runtime requires compatible Node/Chrome CDP session.
            # Defer to native Playwright CDP-safe inspection if Stagehand init fails.
            result = _try_stagehand_v4(url, instruction)
            if result.get("ok"):
                return result
            _log(
                "WARNING",
                "Stagehand extraction fell back to Playwright Chromium",
                url=url,
                reason=result.get("error"),
            )
            pw = inspect_live_page(url, query=instruction)
            pw["action_trace"].insert(
                0,
                {
                    "step": "stagehand_fallback",
                    "url": url,
                    "detail": f"Stagehand fallback to Playwright: {result.get('error')}",
                    "timestamp": utc_now_iso(),
                },
            )
            return pw
        except Exception as exc:
            _log("WARNING", "Stagehand unavailable; falling back to Playwright", error=str(exc))

    return inspect_live_page(url, query=instruction)


def _try_stagehand_v4(url: str, instruction: str) -> dict[str, Any]:
    """Attempt Stagehand extraction using local Chromium binary."""
    chromium_path = get_chromium_path()
    model_api_key = (os.getenv("OPENAI_API_KEY") or os.getenv("MODEL_API_KEY") or "").strip()
    model_name = os.getenv("STAGEHAND_MODEL", "openai/gpt-4o-mini")
    try:
        from stagehand import Stagehand

        client = Stagehand(
            env="LOCAL",
            local_browser_launch_options={
                "executable_path": chromium_path,
                "headless": True,
            },
            model_name=model_name,
            model_api_key=model_api_key,
        )
        client.init()
        page = client.page
        page.goto(url)
        extracted = page.extract(instruction)
        title = page.title() if hasattr(page, "title") else ""
        client.close()
        now = utc_now_iso()
        return {
            "ok": True,
            "engine": "stagehand",
            "url": url,
            "title": str(title),
            "text_excerpt": str(extracted)[:3000],
            "highlights": [],
            "links": [],
            "action_trace": [
                {
                    "step": "navigate",
                    "url": url,
                    "detail": f"Opened live page with Stagehand ({model_name}) + system Chromium",
                    "timestamp": now,
                },
                {
                    "step": "extract",
                    "url": url,
                    "detail": f"Stagehand extracted: {str(extracted)[:180]}",
                    "timestamp": now,
                },
            ],
        }
    except Exception as exc:
        return {"ok": False, "engine": "stagehand", "url": url, "error": str(exc)}
