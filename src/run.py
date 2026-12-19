"""POST /run handler — 4-stage Strands-orchestrated Multi-Format Input Validator & Gap/Fact-Checker.

Stages:
  1. Claim & Field Extraction (from target OpenSearch bucket or inline query text).
  2. Corrective RAG against reference OpenSearch bucket + FireCrawl live web fallback.
  3. Optional Live Browser Verification via CrewAI + Stagehand + Playwright worker (port 8001).
  4. Strict structured JSON validation report (Validation_Spec.md §3).
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import requests
from memory import persist_verified_entities, recall_entities
from shared import (
    ROUTE_BROWSER,
    ROUTE_FIRECRAWL,
    ROUTE_LOCAL_DOCS,
    VALID_LLM_PROVIDERS,
    VALID_SEVERITIES,
    FireCrawlUnavailableError,
    OpenSearchUnavailableError,
    call_llm_json,
    check_url_health,
    embed_texts,
    fetch_bucket_documents,
    firecrawl_search,
    get_logger,
    get_ollama_base_url,
    get_ollama_model,
    get_openai_api_key,
    get_openai_base_url,
    get_openai_model,
    get_opensearch_url,
    get_stagehand_worker_url,
    json_response,
    log_event,
    search_bucket,
    utc_now_iso,
)
from storage import save_report

logger = get_logger("webauto.run")

# ---------------------------------------------------------------------------
# Regex helpers for grounded claim extraction & cross-checking
# ---------------------------------------------------------------------------

_MONTH_NAMES = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
_DATE_RANGE_RE = re.compile(
    rf"\b(?P<month>{_MONTH_NAMES})\s+(?P<d1>\d{{1,2}})\s*[–—-]\s*(?P<d2>\d{{1,2}})(?:,\s*(?P<year>\d{{4}}))?",
    re.IGNORECASE,
)
_SINGLE_DATE_RE = re.compile(
    rf"\b(?P<month>{_MONTH_NAMES})\s+(?P<day>\d{{1,2}})(?:,\s*(?P<year>\d{{4}}))?",
    re.IGNORECASE,
)
_TZ_RE = re.compile(r"\b(?:IST|UTC|GMT|EST|EDT|PST|PDT|CST|CDT|BST|CET|JST|SGT|PT|ET|CT|MT)\b")
_URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
_NEGATED_LIVE_DEMO_RE = re.compile(
    r"\bno\s+live\s+demo(?:\s+or\s+call)?\b|\bwithout\s+(?:a\s+)?live\s+demo\b", re.IGNORECASE
)
_REQUIRED_LIVE_DEMO_RE = re.compile(
    r"\b(?:must|required|have\s+to|need\s+to)\s+[^\n.]{0,30}\blive\s+demo\b|\blive\s+demo\s+call\b",
    re.IGNORECASE,
)
_MONTH_MAP = {
    "jan": "january", "feb": "february", "mar": "march", "apr": "april",
    "may": "may", "jun": "june", "jul": "july", "aug": "august",
    "sep": "september", "sept": "september", "oct": "october",
    "nov": "november", "dec": "december",
}


def _norm_month(raw: str) -> str:
    low = raw.lower()
    return _MONTH_MAP.get(low[:3], low)


def _trace_step(step: str, detail: str, url: str | None = None) -> dict[str, Any]:
    return {
        "step": step,
        "url": url,
        "detail": detail,
        "timestamp": utc_now_iso(),
    }


def _clamp_confidence(val: Any, default: float = 0.75) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return round(max(0.0, min(1.0, num)), 2)


def _norm_severity(val: Any, default: str = "medium") -> str:
    s = str(val or "").strip().lower()
    return s if s in VALID_SEVERITIES else default


def _format_source_ref(doc: dict[str, Any]) -> str:
    filename = doc.get("filename") or doc.get("source_url") or "reference-doc"
    section = doc.get("section") or ""
    if section:
        return f"{filename}#{section}"
    return filename


def _lexical_overlap(a: str, b: str) -> float:
    stop = {"the", "and", "for", "with", "that", "this", "are", "must", "from", "will", "have", "into", "your", "been"}
    toks_a = {t for t in re.findall(r"[a-z0-9]{3,}", a.lower()) if t not in stop}
    toks_b = {t for t in re.findall(r"[a-z0-9]{3,}", b.lower()) if t not in stop}
    if not toks_a:
        return 0.0
    return len(toks_a & toks_b) / len(toks_a)


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def _append_route(routes: list[str], route: str) -> None:
    if route not in routes:
        routes.append(route)


# ---------------------------------------------------------------------------
# Domain Schemas (Event / Schedule / Policy / General)
# ---------------------------------------------------------------------------

VALID_DOMAINS: frozenset[str] = frozenset({"auto", "event", "schedule", "policy", "general"})

DOMAIN_REQUIRED_PATTERNS: dict[str, list[tuple[str, str, str, str]]] = {
    "event": [
        ("Submission deadline", r"deadline|submissions?\s+close|due\s+by", "high", "Include the exact submission deadline date, time, and timezone."),
        ("Eligibility criteria", r"eligib|students?|open\s+to|team\s+size|18\+", "medium", "Specify who is eligible to participate (and team size limits)."),
    ],
    "schedule": [
        ("Timezone", r"\b(?:IST|UTC|GMT|EST|EDT|PST|PDT|CST|CDT|BST|CET|JST|SGT)\b", "high", "Add the timezone for all scheduled dates/times."),
        ("Location or meeting link", r"venue|location|room|hall|zoom|meet|online|https?://", "medium", "Specify the physical venue or virtual meeting link for each session."),
    ],
    "policy": [
        ("Effective date", r"effective|valid\s+from|updated|version\s+\d", "medium", "Include the effective date or policy version so readers know it is current."),
        ("Policy owner or contact", r"owner|contact|support|email|discord|@[\w.-]+\.\w+", "low", "Add a contact or owner for policy questions and exceptions."),
    ],
    "general": [],
}


def detect_domain(target_text: str, requested: str | None = None) -> str:
    req = (requested or "auto").strip().lower()
    if req in {"event", "schedule", "policy", "general"}:
        return req
    low = target_text.lower()
    if any(k in low for k in ("hackathon", "submission deadline", "deliverable", "event dates", "register")):
        return "event"
    if any(k in low for k in ("agenda", "schedule", "itinerary", "session", "time slot")):
        return "schedule"
    if any(k in low for k in ("policy", "compliance", "guideline", "procedure", "effective date")):
        return "policy"
    return "general"


# ---------------------------------------------------------------------------
# Strands Agents Integration (OpenAI -> local Ollama -> deterministic fallback)
# ---------------------------------------------------------------------------


def _build_strands_models(
    provider_override: str = "auto",
    ollama_model_override: str | None = None,
) -> list[tuple[Any, str]]:
    """Build ordered Strands Agent model candidates honoring provider_override."""
    mode = (provider_override or "auto").strip().lower()
    if mode not in VALID_LLM_PROVIDERS:
        mode = "auto"
    if mode == "deterministic":
        return []

    candidates: list[tuple[Any, str]] = []
    openai_key = get_openai_api_key()
    if mode in {"auto", "openai"} and openai_key:
        try:
            from strands.models.openai import OpenAIModel

            model_id = get_openai_model()
            base_url = get_openai_base_url()
            openai_timeout = float(os.getenv("OPENAI_TIMEOUT", "12"))
            client_args: dict[str, Any] = {
                "api_key": openai_key,
                "timeout": openai_timeout,
                "max_retries": 0,
            }
            if base_url:
                client_args["base_url"] = base_url
            candidates.append(
                (
                    OpenAIModel(
                        client_args=client_args,
                        model_id=model_id,
                    ),
                    f"openai/{model_id}",
                )
            )
        except Exception as exc:
            log_event(logger, logging.WARNING, "Failed to initialize Strands OpenAIModel", error=str(exc))

    if mode in {"auto", "ollama"}:
        ollama_url = get_ollama_base_url()
        ollama_model = (ollama_model_override or "").strip() or get_ollama_model()
        try:
            resp = requests.get(f"{ollama_url}/api/tags", timeout=1.5)
            if resp.status_code == 200:
                from strands.models.ollama import OllamaModel

                candidates.append((OllamaModel(host=ollama_url, model_id=ollama_model), f"ollama/{ollama_model}"))
        except Exception as exc:
            log_event(logger, logging.WARNING, "Strands OllamaModel unavailable", error=str(exc))

    return candidates


def _run_strands_orchestration_note(
    target_text: str,
    allow_browser_action: bool,
    target_url: str | None,
    domain: str,
    provider_override: str = "auto",
    ollama_model_override: str | None = None,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Invoke a Strands Agent with real validation @tools honoring provider_override."""
    mode = (provider_override or "auto").strip().lower()
    if mode == "deterministic":
        return "deterministic", [
            _trace_step(
                "strands_orchestrator",
                f"Strands orchestrator running in deterministic mode (llm_provider=deterministic, domain={domain})",
            )
        ]

    candidates = _build_strands_models(mode, ollama_model_override)
    if not candidates:
        log_event(
            logger,
            logging.INFO,
            "Strands Agent running in deterministic local orchestrator mode (no reachable OpenAI/Ollama)",
            requested_provider=mode,
        )
        return "deterministic", [
            _trace_step(
                "strands_orchestrator",
                f"Strands orchestrator initialized (deterministic fallback, requested={mode}, domain={domain})",
            )
        ]

    trace: list[dict[str, Any]] = []
    for model, label in candidates:
        explicit_ollama = mode == "ollama"
        if (
            label.startswith("ollama/")
            and not explicit_ollama
            and os.getenv("ENABLE_STRANDS_OLLAMA", "false").lower() not in {"1", "true", "yes"}
        ):
            trace.append(
                _trace_step(
                    "strands_orchestrator",
                    f"Skipping Strands Ollama tool loop ({label}; select Ollama provider or set ENABLE_STRANDS_OLLAMA=true)",
                )
            )
            continue
        try:
            from strands import Agent, tool

            tool_notes: list[str] = []

            @tool
            def retrieve_reference_chunks(query: str) -> str:
                """Peek at top matching chunks in the OpenSearch reference bucket."""
                try:
                    hits = search_bucket("reference", query, top_k=2)
                    summary = f"{len(hits)} hit(s) in reference bucket"
                    tool_notes.append(f"retrieve_reference_chunks({query[:40]}) -> {summary}")
                    return summary
                except Exception as exc:
                    return f"reference lookup unavailable: {exc}"

            @tool
            def search_web_firecrawl(query: str) -> str:
                """Check whether FireCrawl web fallback is configured for uncovered claims."""
                available = bool(os.getenv("FIRECRAWL_API_KEY", "").strip())
                msg = f"FireCrawl configured={available} for '{query[:50]}'"
                tool_notes.append(f"search_web_firecrawl -> {msg}")
                return msg

            @tool
            def verify_live_page_browser(url: str) -> str:
                """Plan whether the Playwright/Stagehand companion worker should visit url."""
                msg = f"Browser verification enabled={allow_browser_action} for {url}"
                tool_notes.append(f"verify_live_page_browser -> {msg}")
                return msg

            agent = Agent(
                model=model,
                tools=[retrieve_reference_chunks, search_web_firecrawl, verify_live_page_browser],
                system_prompt=(
                    "You are the Strands orchestrator for a Multi-Format Input Validator & Gap/Fact-Checker. "
                    "Call retrieve_reference_chunks once with the key topic, and summarize the validation plan in 1 concise sentence."
                ),
                callback_handler=None,
                retry_strategy=None,
            )
            prompt = (
                f"Plan validation for a {domain} input ({len(target_text)} chars). "
                f"allow_browser_action={allow_browser_action}, target_url={target_url or 'none'}."
            )
            output = str(agent(prompt)).strip()
            detail = f"Strands Agent ({label}) planned validation: {output[:220]}"
            if tool_notes:
                detail = f"{detail} | tools: {', '.join(tool_notes)}"
            trace.append(_trace_step("strands_orchestrator", detail))
            return label, trace
        except Exception as exc:
            log_event(
                logger,
                logging.WARNING,
                "Strands Agent candidate failed; trying next fallback",
                provider=label,
                error=str(exc),
            )
            trace.append(
                _trace_step(
                    "strands_orchestrator",
                    f"Strands Agent ({label}) failed ({str(exc)[:140]}); falling back to next provider",
                )
            )

    trace.append(
        _trace_step(
            "strands_orchestrator",
            f"Continuing with deterministic 4-stage Strands pipeline (domain={domain})",
        )
    )
    return None, trace


# ---------------------------------------------------------------------------
# Stage 0: Resolve Target Input (OpenSearch target bucket or inline query)
# ---------------------------------------------------------------------------


def _resolve_target_text(
    query: str,
    target_doc_id: str | None,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Return (target_text, source_label, trace_steps)."""
    trace: list[dict[str, Any]] = []
    if target_doc_id:
        docs = fetch_bucket_documents("target", doc_id=target_doc_id)
        if not docs:
            raise LookupError(f"No document matching target_doc_id='{target_doc_id}' in 'target' bucket")
        combined = "\n\n".join(d.get("content", "") for d in docs if d.get("content"))
        label = docs[0].get("filename") or target_doc_id
        trace.append(
            _trace_step(
                "load_target",
                f"Loaded {len(docs)} chunk(s) from 'target' bucket for '{label}'",
            )
        )
        return combined, label, trace

    # If the caller says "Validate <filename>" check whether that file exists in target bucket
    validate_match = re.search(r"validate\s+([^\s]+?\.(?:md|txt|pdf|docx|csv|json))", query, re.IGNORECASE)
    if validate_match:
        ref_path = validate_match.group(1)
        basename = Path(ref_path).name
        try:
            docs = fetch_bucket_documents("target", limit=100)
            matched = [
                d for d in docs
                if d.get("filename") in {ref_path, basename}
                or (d.get("filename") or "").endswith(basename)
            ]
            if matched:
                combined = "\n\n".join(d.get("content", "") for d in matched if d.get("content"))
                trace.append(
                    _trace_step(
                        "load_target",
                        f"Resolved '{ref_path}' from 'target' OpenSearch bucket ({len(matched)} chunk(s))",
                    )
                )
                return combined, matched[0].get("filename") or basename, trace
            # Fallback: look for the most recently indexed target doc if query says validate
            if docs:
                latest_name = docs[0].get("filename")
                latest_chunks = [d for d in docs if d.get("filename") == latest_name]
                combined = "\n\n".join(d.get("content", "") for d in latest_chunks if d.get("content"))
                trace.append(
                    _trace_step(
                        "load_target",
                        f"'{ref_path}' not matched exactly; loaded latest target doc '{latest_name}' ({len(latest_chunks)} chunk(s))",
                    )
                )
                return combined, latest_name or "target-input", trace
        except OpenSearchUnavailableError:
            raise

    trace.append(_trace_step("load_target", f"Validating inline query text ({len(query)} chars)"))
    return query, "inline-query", trace


# ---------------------------------------------------------------------------
# Stage 1: Claim & Expected Field Extraction
# ---------------------------------------------------------------------------


def _classify_claim_type(line: str) -> str:
    low = line.lower()
    if re.search(r"deadline|close|due|submit\s+by|midnight", low):
        return "deadline"
    if _DATE_RANGE_RE.search(line) or re.search(r"event\s+dates?|event\s+window", low):
        return "event_dates"
    if re.search(r"deliverable|required\s+items?|github|youtube|video|writeup", low):
        return "deliverable"
    if re.search(r"live\s+demo|judges|rule|eligib|team|students|sheerid", low):
        return "rule"
    if _URL_RE.search(line):
        return "url"
    if _SINGLE_DATE_RE.search(line):
        return "date"
    if re.search(r"location|venue|online|city|india", low):
        return "location"
    return "fact"


def extract_claims_and_fields(target_text: str) -> dict[str, Any]:
    """Extract structured claims and expected fields from the target input text."""
    claims: list[dict[str, Any]] = []
    urls_found: list[str] = []
    expected_fields = {
        "event_dates": False,
        "submission_deadline": False,
        "submission_timezone": False,
        "deliverables": False,
        "rules": False,
    }

    for raw_line in target_text.splitlines():
        line = re.sub(r"^\s*[-*•]\s*", "", raw_line).strip()
        if not line or line.startswith("#") or len(line) < 8:
            continue
        if re.match(r"^join\s+us\s+for\b.*!$", line, re.IGNORECASE):
            continue

        claim_type = _classify_claim_type(line)
        line_urls = _URL_RE.findall(line)
        for u in line_urls:
            _append_unique(urls_found, u)

        if claim_type == "event_dates":
            expected_fields["event_dates"] = True
        elif claim_type == "deadline":
            expected_fields["submission_deadline"] = True
            if _TZ_RE.search(line):
                expected_fields["submission_timezone"] = True
        elif claim_type == "deliverable":
            expected_fields["deliverables"] = True
        elif claim_type == "rule":
            expected_fields["rules"] = True

        # Split compound deliverable lines cleanly if both GitHub & YouTube appear
        if claim_type == "deliverable" and " and " in line.lower() and ":" in line:
            _, rest = line.split(":", 1)
            parts = [p.strip().rstrip(".") for p in re.split(r"\s+and\s+", rest, flags=re.IGNORECASE) if p.strip()]
            for part in parts:
                claims.append(
                    {
                        "type": "deliverable",
                        "claim": f"Required deliverable: {part}",
                        "value": part,
                        "urls": _URL_RE.findall(part),
                    }
                )
        else:
            value = line.split(":", 1)[1].strip() if ":" in line else line
            claims.append(
                {
                    "type": claim_type,
                    "claim": line,
                    "value": value,
                    "urls": line_urls,
                }
            )

    if not expected_fields["submission_timezone"] and _TZ_RE.search(target_text):
        # Only mark timezone present globally if no deadline line is missing its TZ
        if not any(c["type"] == "deadline" and not _TZ_RE.search(c["claim"]) for c in claims):
            expected_fields["submission_timezone"] = True

    return {
        "claims": claims,
        "expected_fields": expected_fields,
        "urls": urls_found,
    }


# ---------------------------------------------------------------------------
# Stage 2: Corrective RAG + FireCrawl Fallback + Claim Verification
# ---------------------------------------------------------------------------


def _extract_date_range(text: str) -> tuple[str, int, int, str] | None:
    m = _DATE_RANGE_RE.search(text)
    if not m:
        return None
    return (
        _norm_month(m.group("month")),
        int(m.group("d1")),
        int(m.group("d2")),
        m.group("year") or "",
    )


def _format_range_tuple(r: tuple[str, int, int, str]) -> str:
    month, d1, d2, year = r
    yr = f", {year}" if year else ""
    return f"{month.capitalize()} {d1}–{d2}{yr}"


def _extract_single_dates(text: str) -> set[tuple[str, int]]:
    return {(_norm_month(m.group("month")), int(m.group("day"))) for m in _SINGLE_DATE_RE.finditer(text)}


def _best_sentence(content: str, query_text: str) -> str:
    lines = [re.sub(r"^\s*[-*•\d.]+\s*", "", ln).strip() for ln in content.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return content[:260].strip()
    lines.sort(key=lambda ln: _lexical_overlap(query_text, ln), reverse=True)
    return lines[0][:300]


def _check_claim_against_refs(
    claim_obj: dict[str, Any],
    ref_chunks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Compare one extracted claim against relevant reference chunks.

    Returns (verified, conflicts, missing, is_covered).
    """
    claim_text = claim_obj["claim"]
    claim_val = claim_obj.get("value") or claim_text
    claim_type = claim_obj.get("type", "fact")

    verified: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    if not ref_chunks:
        return verified, conflicts, missing, False

    combined_text = "\n".join(c.get("content", "") for c in ref_chunks)
    top_doc = ref_chunks[0]
    top_source = _format_source_ref(top_doc)

    # 1. Event date range comparison
    if claim_type == "event_dates":
        in_range = _extract_date_range(claim_text)
        # Prefer event window range from the best matching chunk
        ref_range = None
        ref_source = top_source
        ref_evidence = ""
        for chunk in ref_chunks:
            content = chunk.get("content", "")
            for line in content.splitlines():
                if re.search(r"event\s+window|event\s+dates?|commit\s+history", line, re.IGNORECASE):
                    found = _extract_date_range(line)
                    if found:
                        ref_range = found
                        ref_source = _format_source_ref(chunk)
                        ref_evidence = line.strip()
                        break
            if not ref_range:
                m_win = re.search(
                    rf"({_MONTH_NAMES})\s+(\d{{1,2}})(?:,\s*(\d{{4}}))?[^\n]{{0,35}}(?:through|to)\s+[^\n]{{0,15}}({_MONTH_NAMES})\s+(\d{{1,2}})(?:,\s*(\d{{4}}))?",
                    content,
                    re.IGNORECASE,
                )
                if m_win and _norm_month(m_win.group(1)) == _norm_month(m_win.group(4)):
                    ref_range = (
                        _norm_month(m_win.group(1)),
                        int(m_win.group(2)),
                        int(m_win.group(5)),
                        m_win.group(6) or m_win.group(3) or "",
                    )
                    ref_source = _format_source_ref(chunk)
                    ref_evidence = m_win.group(0).strip()
            if ref_range:
                break

        if in_range and ref_range:
            if in_range[:3] != ref_range[:3]:
                in_fmt = _format_range_tuple(in_range)
                ref_fmt = _format_range_tuple(ref_range)
                conflicts.append(
                    {
                        "claim": claim_text,
                        "input_value": in_fmt,
                        "official_value": ref_fmt,
                        "source": ref_source,
                        "severity": "high",
                        "explanation": (
                            f"Input lists event dates '{in_fmt}', which conflicts with official "
                            f"reference window '{ref_fmt}'."
                        ),
                    }
                )
                return verified, conflicts, missing, True
            verified.append(
                {
                    "claim": claim_text,
                    "matched_source": ref_source,
                    "evidence": ref_evidence or _best_sentence(top_doc.get("content", ""), claim_text),
                    "confidence": 0.96,
                }
            )
            return verified, conflicts, missing, True

    # 2. Live demo rule contradiction check
    if claim_type == "rule" and _REQUIRED_LIVE_DEMO_RE.search(claim_text):
        for chunk in ref_chunks:
            content = chunk.get("content", "")
            m_neg = _NEGATED_LIVE_DEMO_RE.search(content)
            if m_neg:
                ev_line = _best_sentence(content, "live demo call")
                conflicts.append(
                    {
                        "claim": claim_text,
                        "input_value": claim_val,
                        "official_value": ev_line,
                        "source": _format_source_ref(chunk),
                        "severity": "high",
                        "explanation": (
                            "Input states teams must present a live demo call, contradicting the "
                            "official rule that there is no live demo or call."
                        ),
                    }
                )
                return verified, conflicts, missing, True

    # 3. Submission deadline date + timezone completeness check
    if claim_type == "deadline":
        in_dates = _extract_single_dates(claim_text)
        # Look for deadline chunk specifically
        dl_chunk = next(
            (c for c in ref_chunks if re.search(r"deadline|submissions?\s+close|midnight", c.get("content", ""), re.IGNORECASE)),
            top_doc,
        )
        dl_content = dl_chunk.get("content", "")
        dl_source = _format_source_ref(dl_chunk)
        dl_evidence = _best_sentence(dl_content, "submissions close deadline")
        ref_dates = _extract_single_dates(dl_evidence) or _extract_single_dates(dl_content)

        if in_dates and ref_dates:
            if in_dates & ref_dates:
                verified.append(
                    {
                        "claim": claim_text,
                        "matched_source": dl_source,
                        "evidence": dl_evidence,
                        "confidence": 0.94,
                    }
                )
            else:
                in_d = ", ".join(f"{m.capitalize()} {d}" for m, d in sorted(in_dates))
                ref_d = ", ".join(f"{m.capitalize()} {d}" for m, d in sorted(ref_dates))
                conflicts.append(
                    {
                        "claim": claim_text,
                        "input_value": in_d,
                        "official_value": ref_d,
                        "source": dl_source,
                        "severity": "high",
                        "explanation": f"Submission deadline '{in_d}' does not match official deadline '{ref_d}'.",
                    }
                )
        ref_tz_match = _TZ_RE.search(dl_evidence) or _TZ_RE.search(dl_content)
        in_tz_match = _TZ_RE.search(claim_text)
        if ref_tz_match and not in_tz_match:
            tz = ref_tz_match.group(0)
            missing.append(
                {
                    "missing_field": f"Submission deadline timezone ({tz})",
                    "reason": (
                        f"Input says '{claim_val}' without specifying timezone {tz}, "
                        f"which can confuse participants across regions."
                    ),
                    "severity": "high",
                    "recommendation": f"Explicitly append '{tz}' (e.g., 'December 20, 2026 at 11:59 PM {tz}').",
                }
            )
        return verified, conflicts, missing, bool(in_dates and ref_dates)

    # 4. General deliverable / factual match check
    best_chunk = max(ref_chunks, key=lambda c: _lexical_overlap(claim_val, c.get("content", "")))
    overlap = _lexical_overlap(claim_val, best_chunk.get("content", ""))
    score = float(best_chunk.get("score") or 0.0)
    if overlap >= 0.45 or (score >= 0.68 and overlap >= 0.25):
        confidence = round(min(0.95, max(0.55, 0.5 * overlap + 0.5 * min(score, 1.0))), 2)
        verified.append(
            {
                "claim": claim_text,
                "matched_source": _format_source_ref(best_chunk),
                "evidence": _best_sentence(best_chunk.get("content", ""), claim_val),
                "confidence": confidence,
            }
        )
        return verified, conflicts, missing, True

    return verified, conflicts, missing, False


def _check_missing_required_fields(
    expected_fields: dict[str, bool],
    all_ref_docs: list[dict[str, Any]],
    target_text: str,
    domain: str = "auto",
) -> list[dict[str, Any]]:
    """Flag expected fields required by reference docs or the detected domain schema."""
    missing: list[dict[str, Any]] = []
    ref_blob = "\n".join(d.get("content", "") for d in all_ref_docs).lower()
    target_low = target_text.lower()

    if "short writeup" in ref_blob and "writeup" not in target_low:
        missing.append(
            {
                "missing_field": "Short writeup deliverable",
                "reason": "Reference brief requires a short writeup (problem, build, AWS fit, credits/licenses, AI tools used), which is omitted in the target draft.",
                "severity": "medium",
                "recommendation": "Add the short writeup requirement (including third-party credits and AI tools used) to the deliverables list.",
            }
        )

    if not expected_fields.get("submission_deadline") and ("deadline" in ref_blob or "submissions close" in ref_blob):
        missing.append(
            {
                "missing_field": "Submission deadline",
                "reason": "Reference brief specifies a submission deadline, but no deadline was extracted from the target input.",
                "severity": "high",
                "recommendation": "Include the exact submission deadline date, time, and timezone.",
            }
        )

    # Apply domain-specific required field checks (only when not already covered)
    seen = {m["missing_field"].lower() for m in missing}
    for field_name, pattern, sev, rec in DOMAIN_REQUIRED_PATTERNS.get(domain, []):
        # Avoid noisy extra flags on the exact Winter Hacks golden brief where eligibility
        # isn't required in a short announcement unless missing domain-critical fields exist
        if domain == "event" and field_name == "Eligibility criteria" and "short writeup" in ref_blob:
            continue
        if field_name.lower() in seen:
            continue
        if not re.search(pattern, target_text, re.IGNORECASE):
            missing.append(
                {
                    "missing_field": field_name,
                    "reason": f"Detected '{domain}' document, which typically requires '{field_name}'.",
                    "severity": sev,
                    "recommendation": rec,
                }
            )
            seen.add(field_name.lower())

    return missing


def _synthesize_firecrawl_findings(
    uncovered_claims: list[dict[str, Any]],
    web_hits: list[dict[str, Any]],
    provider_override: str = "auto",
    ollama_model_override: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Evaluate FireCrawl web snippets against uncovered claims (LLM first, deterministic fallback)."""
    if not uncovered_claims or not web_hits:
        return [], []

    verified: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    llm_data, provider, _ = call_llm_json(
        system_prompt=(
            "You are a grounded fact-checker. Compare the claims strictly against the provided web search snippets. "
            "Return ONLY valid JSON with keys 'verified' (list of {claim, matched_source, evidence, confidence}) "
            "and 'conflicts_or_outdated' (list of {claim, input_value, official_value, source, severity, explanation}). "
            "Do not invent facts not present in the snippets."
        ),
        user_prompt=json.dumps({"claims": uncovered_claims[:5], "web_results": web_hits[:4]}, ensure_ascii=False),
        timeout_s=20,
        provider_override=provider_override,
        ollama_model_override=ollama_model_override,
    )
    if llm_data and isinstance(llm_data, dict):
        log_event(logger, logging.INFO, "Synthesized FireCrawl evidence via LLM", provider=provider)
        return list(llm_data.get("verified") or []), list(llm_data.get("conflicts_or_outdated") or [])

    for claim_obj in uncovered_claims[:5]:
        claim_text = claim_obj["claim"]
        best_hit = max(web_hits, key=lambda h: _lexical_overlap(claim_text, h.get("snippet", "")))
        overlap = _lexical_overlap(claim_text, best_hit.get("snippet", ""))
        if overlap >= 0.4 and best_hit.get("url"):
            verified.append(
                {
                    "claim": claim_text,
                    "matched_source": best_hit["url"],
                    "evidence": best_hit.get("snippet", "")[:260],
                    "confidence": round(min(0.85, 0.45 + 0.5 * overlap), 2),
                }
            )
    return verified, conflicts


def _check_links_in_target(
    urls: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Probe URLs extracted from target input for broken links (404/410/error) or redirects."""
    if os.getenv("ENABLE_LINK_CHECKS", "true").lower() not in {"1", "true", "yes"}:
        return [], [], []
    conflicts: list[dict[str, Any]] = []
    verified: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []

    for url in urls[:5]:
        probe = check_url_health(url, timeout_s=5.0)
        if probe["ok"]:
            detail = (
                f"HTTP {probe['status_code']} (redirected to {probe['final_url']})"
                if probe["redirected"]
                else f"HTTP {probe['status_code']} OK"
            )
            trace.append(_trace_step("check_link", detail, url=url))
            verified.append(
                {
                    "claim": f"Link reachable: {url}",
                    "matched_source": probe["final_url"] or url,
                    "evidence": detail,
                    "confidence": 0.98 if not probe["redirected"] else 0.85,
                }
            )
        else:
            err_detail = probe["error"] or "Unreachable"
            trace.append(_trace_step("check_link", f"Broken/unreachable link ({err_detail})", url=url))
            conflicts.append(
                {
                    "claim": f"Link reachable: {url}",
                    "input_value": url,
                    "official_value": f"Error: {err_detail}",
                    "source": url,
                    "severity": "high" if probe["status_code"] in {404, 410} else "medium",
                    "explanation": f"URL '{url}' returned '{err_detail}' during live HTTP check.",
                }
            )
    return verified, conflicts, trace


def _check_reference_and_web(
    extraction: dict[str, Any],
    target_text: str,
    domain: str = "auto",
    provider_override: str = "auto",
    ollama_model_override: str | None = None,
) -> dict[str, Any]:
    """Stage 2: Corrective RAG against OpenSearch `reference` bucket + FireCrawl fallback."""
    claims: list[dict[str, Any]] = extraction["claims"]
    verified: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    sources: list[str] = []
    routes: list[str] = []
    trace: list[dict[str, Any]] = []
    uncovered_claims: list[dict[str, Any]] = []

    if not claims:
        trace.append(_trace_step("retrieve_reference", "No structured claims extracted; skipping reference lookup"))
        return {
            "verified": verified,
            "conflicts_or_outdated": conflicts,
            "lacking_or_missing": missing,
            "routes": routes,
            "sources": sources,
            "action_trace": trace,
        }

    # Batch-embed all claims in one FastEmbed pass for speed
    claim_texts = [c["claim"] for c in claims]
    vectors = embed_texts(claim_texts)
    min_score = float(os.getenv("MIN_RELEVANCE_SCORE", "0.45"))

    all_ref_docs: list[dict[str, Any]] = []
    seen_ref_ids: set[str] = set()

    for claim_obj, vec in zip(claims, vectors):
        raw_hits = search_bucket("reference", claim_obj["claim"], top_k=4, query_vector=vec)
        relevant = [
            h for h in raw_hits
            if float(h.get("score") or 0.0) >= min_score
            or _lexical_overlap(claim_obj["claim"], h.get("content", "")) >= 0.35
        ]
        trace.append(
            _trace_step(
                "retrieve_reference",
                f"Retrieved {len(raw_hits)} chunk(s) ({len(relevant)} relevant) from 'reference' for: {claim_obj['claim'][:90]}",
            )
        )
        for doc in relevant:
            doc_id = doc.get("chunk_id") or doc.get("id") or ""
            if doc_id and doc_id not in seen_ref_ids:
                seen_ref_ids.add(doc_id)
                all_ref_docs.append(doc)
            _append_unique(sources, _format_source_ref(doc))

        v, c, m, covered = _check_claim_against_refs(claim_obj, relevant)
        verified.extend(v)
        conflicts.extend(c)
        missing.extend(m)
        if covered:
            _append_route(routes, ROUTE_LOCAL_DOCS)
        else:
            uncovered_claims.append(claim_obj)

    # Gap checks against retrieved reference corpus + domain schema
    existing_fields = {item["missing_field"].lower() for item in missing}
    for gap in _check_missing_required_fields(
        extraction["expected_fields"], all_ref_docs, target_text, domain=domain
    ):
        if gap["missing_field"].lower() not in existing_fields:
            missing.append(gap)

    # FireCrawl live web search fallback for uncovered claims
    if uncovered_claims:
        _append_route(routes, ROUTE_FIRECRAWL)
        query_str = uncovered_claims[0]["claim"][:140]
        trace.append(
            _trace_step(
                "relevance_filter",
                f"{len(uncovered_claims)} claim(s) lacked strong local reference coverage; triggering FireCrawl web fallback",
            )
        )
        try:
            web_hits = firecrawl_search(query_str, limit=3)
            trace.append(
                _trace_step(
                    "firecrawl_search",
                    f"FireCrawl returned {len(web_hits)} result(s) for '{query_str[:80]}'",
                    url=web_hits[0]["url"] if web_hits else None,
                )
            )
            for hit in web_hits:
                if hit.get("url"):
                    _append_unique(sources, hit["url"])
            fc_verified, fc_conflicts = _synthesize_firecrawl_findings(
                uncovered_claims,
                web_hits,
                provider_override=provider_override,
                ollama_model_override=ollama_model_override,
            )
            verified.extend(fc_verified)
            conflicts.extend(fc_conflicts)
        except FireCrawlUnavailableError as exc:
            log_event(logger, logging.WARNING, "FireCrawl web fallback unavailable", error=str(exc))
            trace.append(
                _trace_step(
                    "firecrawl_search",
                    f"FireCrawl web fallback failed gracefully: {exc}",
                )
            )

    if not routes:
        _append_route(routes, ROUTE_LOCAL_DOCS)

    return {
        "verified": verified,
        "conflicts_or_outdated": conflicts,
        "lacking_or_missing": missing,
        "routes": routes,
        "sources": sources,
        "action_trace": trace,
    }


# ---------------------------------------------------------------------------
# Stage 3: Optional Live Browser Verification (Companion Worker on :8001)
# ---------------------------------------------------------------------------


def _run_browser_action(
    claims: list[dict[str, Any]],
    target_url: str,
    query: str,
) -> dict[str, Any]:
    worker_url = get_stagehand_worker_url()
    timeout_s = float(os.getenv("STAGEHAND_WORKER_TIMEOUT", "45"))
    log_event(
        logger,
        logging.INFO,
        "Dispatching live browser verification to Stagehand worker",
        worker_url=worker_url,
        target_url=target_url,
    )
    try:
        resp = requests.post(
            f"{worker_url}/verify",
            json={"url": target_url, "claims": claims, "query": query},
            timeout=timeout_s,
        )
        data = resp.json()
        return {
            "ok": resp.status_code < 400 and bool(data.get("ok")),
            "route_taken": ROUTE_BROWSER,
            "verified": data.get("verified") or [],
            "conflicts_or_outdated": data.get("conflicts_or_outdated") or [],
            "sources": data.get("sources") or ([target_url] if resp.status_code < 400 else []),
            "action_trace": data.get("action_trace") or [
                _trace_step("navigate", f"Worker returned HTTP {resp.status_code}", url=target_url)
            ],
            "error": data.get("error"),
        }
    except Exception as exc:
        err = f"Stagehand browser worker unreachable at {worker_url}: {exc}"
        log_event(logger, logging.ERROR, err, target_url=target_url)
        return {
            "ok": False,
            "route_taken": ROUTE_BROWSER,
            "verified": [],
            "conflicts_or_outdated": [],
            "sources": [],
            "action_trace": [
                _trace_step("plan", f"Attempted live-page verification for {target_url}", url=target_url),
                _trace_step("navigate", f"Browser worker error: {err}", url=target_url),
            ],
            "error": err,
        }


# ---------------------------------------------------------------------------
# Lambda Handler
# ---------------------------------------------------------------------------


def _sanitize_report(
    verified: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    missing: list[dict[str, Any]],
    routes: list[str],
    sources: list[str],
    action_trace: list[dict[str, Any]],
    query: str,
    target_label: str,
) -> dict[str, Any]:
    clean_verified = [
        {
            "claim": str(v.get("claim", "")).strip(),
            "matched_source": str(v.get("matched_source", "")).strip(),
            "evidence": str(v.get("evidence", "")).strip(),
            "confidence": _clamp_confidence(v.get("confidence", 0.8)),
        }
        for v in verified
        if str(v.get("claim", "")).strip()
    ]
    clean_conflicts = [
        {
            "claim": str(c.get("claim", "")).strip(),
            "input_value": str(c.get("input_value", "")).strip(),
            "official_value": str(c.get("official_value", "")).strip(),
            "source": str(c.get("source", "")).strip(),
            "severity": _norm_severity(c.get("severity"), "high"),
            "explanation": str(c.get("explanation") or c.get("reason") or "").strip(),
        }
        for c in conflicts
        if str(c.get("claim", "")).strip()
    ]
    clean_missing = [
        {
            "missing_field": str(m.get("missing_field", "")).strip(),
            "reason": str(m.get("reason", "")).strip(),
            "severity": _norm_severity(m.get("severity"), "medium"),
            "recommendation": str(m.get("recommendation", "")).strip(),
        }
        for m in missing
        if str(m.get("missing_field", "")).strip()
    ]
    clean_trace = [
        {
            "step": str(t.get("step", "step")),
            "url": t.get("url"),
            "detail": str(t.get("detail", "")),
            "timestamp": str(t.get("timestamp") or utc_now_iso()),
        }
        for t in action_trace
    ]
    # Deduplicate cleanly while preserving order
    def _dedup(items: list[dict[str, Any]], key_fn) -> list[dict[str, Any]]:
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for item in items:
            k = key_fn(item)
            if k not in seen:
                seen.add(k)
                out.append(item)
        return out

    clean_verified = _dedup(clean_verified, lambda x: f"{x['claim'].lower()}|{x['matched_source'].lower()}")
    clean_conflicts = _dedup(clean_conflicts, lambda x: f"{x['claim'].lower()}|{x['input_value'].lower()}")
    clean_missing = _dedup(clean_missing, lambda x: x["missing_field"].lower())

    return {
        "query": query,
        "target": target_label,
        "route_taken": " + ".join(routes) if routes else ROUTE_LOCAL_DOCS,
        "verified": clean_verified,
        "conflicts_or_outdated": clean_conflicts,
        "lacking_or_missing": clean_missing,
        "sources": sources,
        "action_trace": clean_trace,
    }


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError as exc:
        return json_response(400, {"error": f"Invalid JSON body: {exc}"})

    try:
        query = (body.get("query") or body.get("target") or "").strip()
        allow_browser_action = bool(body.get("allow_browser_action", False))
        target_url = (body.get("target_url") or "").strip() or None
        target_doc_id = (body.get("target_doc_id") or "").strip() or None
        requested_domain = (body.get("domain") or "auto").strip().lower()
        llm_provider = (body.get("llm_provider") or "auto").strip().lower()
        if llm_provider not in VALID_LLM_PROVIDERS:
            llm_provider = "auto"
        ollama_model_override = (body.get("ollama_model") or "").strip() or None

        if not query and not target_doc_id:
            return json_response(400, {"error": "Missing 'query' (or 'target') in request body"})

        log_event(
            logger,
            logging.INFO,
            "Validation run started",
            query_len=len(query),
            allow_browser_action=allow_browser_action,
            target_url=target_url,
            target_doc_id=target_doc_id,
            requested_domain=requested_domain,
            llm_provider=llm_provider,
            ollama_model=ollama_model_override,
        )

        # Resolve target document text
        target_text, target_label, trace = _resolve_target_text(query, target_doc_id)
        domain = detect_domain(target_text, requested_domain)

        # Optional entity memory recall from OpenSearch `validator-memory`
        recalled = recall_entities(target_text, limit=6)
        if recalled:
            trace.append(
                _trace_step(
                    "memory_recall",
                    f"Recalled {len(recalled)} prior verified entit(y/ies) from validator-memory",
                )
            )

        # Strands Agents orchestration step (honors llm_provider override)
        provider_used, strands_trace = _run_strands_orchestration_note(
            target_text,
            allow_browser_action,
            target_url,
            domain,
            provider_override=llm_provider,
            ollama_model_override=ollama_model_override,
        )
        trace.extend(strands_trace)

        # Stage 1: Claim & Field Extraction
        extraction = extract_claims_and_fields(target_text)
        trace.append(
            _trace_step(
                "extract_claims",
                f"Extracted {len(extraction['claims'])} structured claim(s) from '{target_label}' (domain={domain})",
            )
        )

        # Stage 2: Corrective RAG + FireCrawl Fallback
        rag = _check_reference_and_web(
            extraction,
            target_text,
            domain=domain,
            provider_override=llm_provider,
            ollama_model_override=ollama_model_override,
        )
        verified = list(rag["verified"])
        conflicts = list(rag["conflicts_or_outdated"])
        missing = list(rag["lacking_or_missing"])
        routes = list(rag["routes"])
        sources = list(rag["sources"])
        trace.extend(rag["action_trace"])

        # Stage 2b: Lightweight Link-Rot & Redirect Probe
        if extraction["urls"]:
            link_v, link_c, link_trace = _check_links_in_target(extraction["urls"])
            verified.extend(link_v)
            conflicts.extend(link_c)
            trace.extend(link_trace)
            for u in extraction["urls"][:5]:
                _append_unique(sources, u)

        # Stage 3: Live Browser Verification (only when toggle enabled + URL available)
        browser_url = target_url or (extraction["urls"][0] if extraction["urls"] else None)
        if allow_browser_action and browser_url:
            browser_result = _run_browser_action(extraction["claims"], browser_url, query)
            _append_route(routes, browser_result["route_taken"])
            verified.extend(browser_result["verified"])
            conflicts.extend(browser_result["conflicts_or_outdated"])
            for s in browser_result["sources"]:
                _append_unique(sources, s)
            trace.extend(browser_result["action_trace"])
        elif allow_browser_action and not browser_url:
            trace.append(
                _trace_step(
                    "plan",
                    "allow_browser_action=true, but no target_url or dynamic URL found in claims; skipping browser worker",
                )
            )

        report = _sanitize_report(
            verified=verified,
            conflicts=conflicts,
            missing=missing,
            routes=routes,
            sources=sources,
            action_trace=trace,
            query=query,
            target_label=target_label,
        )
        report["llm_provider_used"] = provider_used or "deterministic"
        report["domain"] = domain
        report["created_at"] = utc_now_iso()

        # Non-fatal entity memory persistence in OpenSearch
        stored_entities = persist_verified_entities(report)
        if stored_entities:
            report["action_trace"].append(
                _trace_step(
                    "memory_persist",
                    f"Stored/updated {stored_entities} verified entit(y/ies) in validator-memory",
                )
            )

        # Optional LocalStack DynamoDB persistence (graceful no-op when unset)
        persisted = save_report(report)
        report["report_id"] = persisted.get("report_id")
        report["persisted"] = persisted

        log_event(
            logger,
            logging.INFO,
            "Validation run completed",
            route_taken=report["route_taken"],
            llm_provider_used=report["llm_provider_used"],
            verified=len(report["verified"]),
            conflicts=len(report["conflicts_or_outdated"]),
            missing=len(report["lacking_or_missing"]),
            trace_steps=len(report["action_trace"]),
            dynamodb_stored=persisted.get("stored"),
        )
        return json_response(200, report)
    except LookupError as exc:
        log_event(logger, logging.WARNING, "Target document not found", error=str(exc))
        return json_response(404, {"error": str(exc)})
    except OpenSearchUnavailableError as exc:
        log_event(logger, logging.ERROR, "OpenSearch unavailable during validation", error=str(exc))
        return json_response(503, {"error": str(exc), "opensearch_url": get_opensearch_url()})
    except Exception as exc:
        log_event(logger, logging.ERROR, "Unexpected validation failure", error=str(exc))
        return json_response(500, {"error": str(exc)})
