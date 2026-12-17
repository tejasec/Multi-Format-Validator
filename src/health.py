import json
import os


def lambda_handler(event, context):
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "status": "ok",
            "service": "autonomous-rag-web-agent",
            "opensearch_url": os.getenv("OPENSEARCH_URL"),
            "ollama_base_url": os.getenv("OLLAMA_BASE_URL"),
        }),
    }
