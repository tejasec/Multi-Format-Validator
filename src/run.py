import json
import os


def _run_corrective_rag(query: str) -> dict:
    """
    Stage 1 (FireCrawl Agent pattern):
    1. Query OpenSearch / Milvus for top local PDF chunks.
    2. Evaluate chunk relevance against the query.
    3. If insufficient, fall back to FireCrawl live web search.
    """
    # TODO (Day 2): Replace with OpenSearch retrieval + LlamaIndex relevance filter
    local_chunks_found = False

    if local_chunks_found:
        return {
            "route_taken": "Local Docs",
            "context": ["Sample local chunk"],
            "sources": ["uploaded_document.pdf"],
        }

    # Fallback to FireCrawl web search
    firecrawl_key = os.getenv("FIRECRAWL_API_KEY", "")
    # TODO (Day 2): Call FirecrawlApp(api_key=firecrawl_key).search(query)
    return {
        "route_taken": "FireCrawl Web Fallback",
        "context": ["Web search fallback result placeholder"],
        "sources": ["https://example.com"],
        "firecrawl_configured": bool(firecrawl_key),
    }


def _run_browser_action(query: str, target_url: str | None) -> dict:
    """
    Stage 2 (Web Browsing Agent pattern):
    CrewAI Planner -> Stagehand/Playwright Browser Automation -> Synthesis.
    """
    # TODO (Day 2/3): Dispatch CrewAI + Stagehand flow when dynamic page interaction is needed
    return {
        "route_taken": "Stagehand Browser Action",
        "action_trace": [
            {"step": "plan", "detail": f"Planned browser task for: {query}"},
            {"step": "navigate", "url": target_url or "auto-discovered"},
        ],
        "extracted_output": "Browser extraction placeholder",
    }


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body") or "{}")
        query = (body.get("query") or "").strip()
        allow_browser_action = bool(body.get("allow_browser_action", False))
        target_url = body.get("target_url")

        if not query:
            return {
                "statusCode": 400,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"error": "Missing 'query' in request body"}),
            }

        # TODO (Day 3): Wrap routing decisions in a Strands Agent orchestrator
        rag_result = _run_corrective_rag(query)

        action_trace = []
        route_taken = rag_result["route_taken"]
        sources = rag_result["sources"]

        if allow_browser_action:
            browser_result = _run_browser_action(query, target_url)
            route_taken = f"{route_taken} + {browser_result['route_taken']}"
            action_trace = browser_result["action_trace"]

        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "query": query,
                "route_taken": route_taken,
                "answer": "Starter response — wire LLM synthesis here.",
                "sources": sources,
                "action_trace": action_trace,
            }),
        }
    except Exception as exc:
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": str(exc)}),
        }
