"""3-agent CrewAI + Stagehand/Playwright browser verification flow.

Pipeline:
  1. Planner Agent -> turns target URL + claims into a structured verification task.
  2. Browser Automation Agent -> calls Stagehand / Playwright (system Chromium) to inspect live DOM.
  3. Synthesis Agent -> compares live page evidence against claims and emits findings + action_trace.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

from stagehand_tool import run_browser_extract, utc_now_iso


def _log(level: str, message: str, **fields: Any) -> None:
    payload = {"ts": utc_now_iso(), "level": level, "logger": "webauto.worker.flow", "message": message, **fields}
    print(json.dumps(payload, ensure_ascii=False), file=sys.stderr, flush=True)


def _try_crewai_synthesis(
    url: str,
    claims: list[dict[str, Any]],
    query: str,
    page_result: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Run CrewAI 3-agent orchestration when an API LLM key (or opt-in CrewAI Ollama) is configured."""
    openai_key = (os.getenv("OPENAI_API_KEY") or os.getenv("MODEL_API_KEY") or "").strip()
    enable_ollama_crew = os.getenv("ENABLE_CREWAI_OLLAMA", "false").lower() in {"1", "true", "yes"}
    if not openai_key and not enable_ollama_crew:
        return None, "Skipped CrewAI LLM synthesis (no OPENAI_API_KEY/MODEL_API_KEY; set ENABLE_CREWAI_OLLAMA=true to run CrewAI on local Ollama)"

    try:
        from crewai import LLM, Agent, Crew, Process, Task

        if openai_key:
            llm = LLM(
                model=os.getenv("CREWAI_MODEL", "openai/gpt-4o-mini"),
                api_key=openai_key,
            )
        else:
            ollama_base = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
            ollama_model = os.getenv("OLLAMA_MODEL", "qwen3:4b")
            llm = LLM(model=f"ollama/{ollama_model}", base_url=ollama_base)

        planner = Agent(
            role="Verification Planner",
            goal="Turn input claims and target URL into a crisp live-page verification checklist.",
            backstory="Specialist in event, deadline, and compliance verification.",
            llm=llm,
            verbose=False,
            allow_delegation=False,
        )
        browser_agent = Agent(
            role="Browser Automation Analyst",
            goal="Interpret extracted DOM text, title, links, and deadline cues from the live webpage.",
            backstory="Grounded analyst who strictly relies on live page text returned by Stagehand/Playwright.",
            llm=llm,
            verbose=False,
            allow_delegation=False,
        )
        synthesizer = Agent(
            role="Fact-Check Synthesizer",
            goal="Return strict JSON with verified and conflicts_or_outdated lists grounded in the live page.",
            backstory="Outputs concise JSON findings with source URL citations.",
            llm=llm,
            verbose=False,
            allow_delegation=False,
        )

        claims_json = json.dumps(claims[:8], ensure_ascii=False)
        excerpt = (page_result.get("text_excerpt") or "")[:2000]

        t1 = Task(
            description=f"Plan verification checks for URL {url} and query '{query}'. Claims: {claims_json}",
            expected_output="Bullet list of specific facts/dates/rules to check on the live page.",
            agent=planner,
        )
        t2 = Task(
            description=(
                f"Analyze the live page snapshot from {url}.\n"
                f"Title: {page_result.get('title')}\n"
                f"Text: {excerpt}\n"
                f"Highlights: {page_result.get('highlights')}"
            ),
            expected_output="Structured observations grounded strictly in the live page text.",
            agent=browser_agent,
        )
        t3 = Task(
            description=(
                "Compare the observations against the input claims. Return ONLY valid JSON with keys "
                "'summary' (string), 'verified' (list of {claim, matched_source, evidence, confidence}), "
                "and 'conflicts_or_outdated' (list of {claim, input_value, official_value, source, severity, explanation})."
            ),
            expected_output="Strict JSON object.",
            agent=synthesizer,
        )

        crew = Crew(
            agents=[planner, browser_agent, synthesizer],
            tasks=[t1, t2, t3],
            process=Process.sequential,
            verbose=False,
        )
        raw = str(crew.kickoff())
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return None, f"CrewAI returned non-JSON output: {raw[:200]}"
        parsed = json.loads(match.group(0))
        return parsed, None
    except Exception as exc:
        _log("WARNING", "CrewAI synthesis failed", error=str(exc))
        return None, str(exc)


def _deterministic_synthesis(
    url: str,
    claims: list[dict[str, Any]],
    page_result: dict[str, Any],
) -> dict[str, Any]:
    title = page_result.get("title") or ""
    excerpt = page_result.get("text_excerpt") or ""
    low = excerpt.lower()
    verified: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    for claim_obj in claims[:8]:
        claim_text = str(claim_obj.get("claim") or claim_obj.get("value") or "").strip()
        if not claim_text:
            continue
        tokens = [t for t in re.findall(r"[a-z0-9]+", claim_text.lower()) if len(t) >= 4]
        matched = [t for t in tokens if t in low]
        if matched and len(matched) / max(len(tokens), 1) >= 0.6:
            verified.append(
                {
                    "claim": claim_text,
                    "matched_source": url,
                    "evidence": excerpt[:220],
                    "confidence": round(min(0.85, len(matched) / max(len(tokens), 1)), 2),
                }
            )

    summary = (
        f"Inspected live page '{title or url}' ({len(excerpt)} chars). "
        f"Found {len(page_result.get('highlights') or [])} date/deadline cue(s)."
        if page_result.get("ok")
        else f"Live page verification failed for {url}: {page_result.get('error')}"
    )
    return {"summary": summary, "verified": verified, "conflicts_or_outdated": conflicts}


def run_browser_verification(
    url: str,
    claims: list[dict[str, Any]] | None = None,
    query: str = "",
) -> dict[str, Any]:
    """Execute Planner -> Browser Automation (Stagehand/Playwright) -> Synthesis."""
    claims = claims or []
    trace: list[dict[str, Any]] = []

    # Step 1: Planner
    trace.append(
        {
            "step": "plan",
            "url": url,
            "detail": f"Planned live-page verification for {url} ({len(claims)} claim(s))",
            "timestamp": utc_now_iso(),
        }
    )

    # Step 2: Browser Automation (Stagehand + Playwright native Chromium)
    instruction = f"Extract title, event dates, registration/submission deadlines, and rules relevant to: {query or 'verification claims'}"
    page_result = run_browser_extract(url, instruction)
    trace.extend(page_result.get("action_trace") or [])

    # Step 3: Synthesis (CrewAI when configured, else grounded deterministic synthesis)
    synthesis = None
    crew_note = None
    if page_result.get("ok"):
        synthesis, crew_note = _try_crewai_synthesis(url, claims, query, page_result)
        if crew_note:
            _log("INFO", "Using deterministic live-page synthesis", note=crew_note)

    if synthesis is None:
        synthesis = _deterministic_synthesis(url, claims, page_result)
        synth_detail = synthesis["summary"]
        if crew_note:
            synth_detail = f"{synth_detail} [{crew_note}]"
    else:
        synth_detail = f"CrewAI synthesis complete: {synthesis.get('summary', '')}"

    trace.append(
        {
            "step": "synthesize",
            "url": url,
            "detail": synth_detail,
            "timestamp": utc_now_iso(),
        }
    )

    return {
        "ok": bool(page_result.get("ok")),
        "route_taken": "Stagehand Browser Action",
        "engine": page_result.get("engine", "playwright"),
        "url": page_result.get("url", url),
        "title": page_result.get("title", ""),
        "status_code": page_result.get("status_code"),
        "highlights": page_result.get("highlights", []),
        "summary": synthesis.get("summary", ""),
        "verified": synthesis.get("verified", []),
        "conflicts_or_outdated": synthesis.get("conflicts_or_outdated", []),
        "sources": [page_result.get("url", url)] if page_result.get("ok") else [],
        "action_trace": trace,
        "error": page_result.get("error"),
    }
