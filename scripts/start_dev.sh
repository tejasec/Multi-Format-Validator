#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="/tmp/multi-format-validator-pids"
CACHE_DIR="/tmp/fastembed_cache"

cd "$ROOT_DIR"

echo "[Multi-Format Validator] Loading .env (values never printed)..."
if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

echo "[Multi-Format Validator] Ensuring Docker & OpenSearch (:9200)..."
if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker daemon is not running. Start it with: sudo systemctl start docker" >&2
  exit 1
fi
if ! docker compose up -d; then
  if docker ps -a --format '{{.Names}}' | grep -qx 'validator-opensearch'; then
    echo "  Existing 'validator-opensearch' container found; starting it..."
    docker start validator-opensearch >/dev/null
  else
    exit 1
  fi
fi
for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:9200/_cluster/health >/dev/null 2>&1; then
    echo "  OpenSearch ready."
    break
  fi
  sleep 2
done

: > "$PID_FILE"

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  if command -v ollama >/dev/null 2>&1; then
    echo "[Multi-Format Validator] Starting Ollama (:11434)..."
    if [[ "${SAM_EXPOSE_OLLAMA:-0}" == "1" ]]; then
      OLLAMA_HOST=0.0.0.0:11434 nohup ollama serve >/tmp/multi-format-validator-ollama.log 2>&1 &
    else
      nohup ollama serve >/tmp/multi-format-validator-ollama.log 2>&1 &
    fi
    echo "ollama:$!" >> "$PID_FILE"
    sleep 2
  fi
else
  echo "[Multi-Format Validator] Ollama already running on :11434."
fi

if ! curl -sf http://127.0.0.1:8001/health >/dev/null 2>&1; then
  echo "[Multi-Format Validator] Starting Stagehand/Playwright worker (:8001)..."
  nohup "$ROOT_DIR/worker/.venv/bin/python" "$ROOT_DIR/worker/stagehand_worker.py" --port 8001 \
    >/tmp/multi-format-validator-worker.log 2>&1 &
  echo "worker:$!" >> "$PID_FILE"
  for i in $(seq 1 15); do
    if curl -sf http://127.0.0.1:8001/health >/dev/null 2>&1; then
      echo "  Browser worker ready."
      break
    fi
    sleep 1
  done
else
  echo "[Multi-Format Validator] Browser worker already running on :8001."
fi

if ! [[ -f "$ROOT_DIR/.aws-sam/build/template.yaml" ]]; then
  echo "[Multi-Format Validator] Running sam build --use-container..."
  sam build --use-container
fi

if ! curl -sf http://127.0.0.1:3000/health >/dev/null 2>&1; then
  echo "[Multi-Format Validator] Starting AWS SAM Local API (:3000)..."
  # Build a mode-600 --env-vars file so host localhost URLs in .env never override
  # container-reachable host.docker.internal URLs and API keys stay out of ps aux.
  SAM_ENV_FILE="/tmp/multi-format-validator-sam-env.json"
  "$ROOT_DIR/.venv/bin/python" - <<PY
import json, os
from pathlib import Path
env = {}
ef = Path("$ROOT_DIR/.env")
if ef.exists():
    for line in ef.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
params = {
    "OPENSEARCH_URL": "http://host.docker.internal:9200",
    "OLLAMA_BASE_URL": "http://host.docker.internal:11434",
    "STAGEHAND_WORKER_URL": "http://host.docker.internal:8001",
    "LOCALSTACK_URL": "http://host.docker.internal:4566" if env.get("LOCALSTACK_URL") else "",
    "FIRECRAWL_API_KEY": env.get("FIRECRAWL_API_KEY", ""),
    "OPENAI_API_KEY": env.get("OPENAI_API_KEY") or env.get("PRUNE_API_KEY") or env.get("MODEL_API_KEY") or "",
    "OPENAI_BASE_URL": env.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
    "OPENAI_MODEL": env.get("OPENAI_MODEL") or "gpt-4o-mini",
}
Path("$SAM_ENV_FILE").write_text(json.dumps({"Parameters": params}), encoding="utf-8")
os.chmod("$SAM_ENV_FILE", 0o600)
PY
  nohup sam local start-api \
    --port 3000 \
    --add-host host.docker.internal:host-gateway \
    --warm-containers EAGER \
    --env-vars "$SAM_ENV_FILE" \
    >/tmp/multi-format-validator-sam.log 2>&1 &
  echo "sam:$!" >> "$PID_FILE"
  for i in $(seq 1 20); do
    if curl -sf http://127.0.0.1:3000/health >/dev/null 2>&1; then
      echo "  SAM Local API ready."
      break
    fi
    sleep 1
  done
else
  echo "[Multi-Format Validator] SAM Local API already listening on :3000."
fi

# Helper: ensure host FastEmbed cache exists and copy it into warm Lambda containers
# to avoid 1.3GB re-downloads (and 300s timeouts) inside IngestFunction / RunFunction.
ensure_host_cache() {
  if [[ -d "$CACHE_DIR/models--Qdrant--bge-large-en-v1.5-onnx/snapshots" ]] \
    && ! ls "$CACHE_DIR"/models--Qdrant--bge-large-en-v1.5-onnx/blobs/*.incomplete >/dev/null 2>&1; then
    return 0
  fi
  if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
    echo "[Multi-Format Validator] Pre-caching FastEmbed model (BAAI/bge-large-en-v1.5) into $CACHE_DIR..."
    FASTEMBED_CACHE_PATH="$CACHE_DIR" "$ROOT_DIR/.venv/bin/python" -c \
      "from fastembed import TextEmbedding; TextEmbedding(model_name='BAAI/bge-large-en-v1.5', cache_dir='$CACHE_DIR')" \
      || echo "  WARN: FastEmbed pre-cache failed; Lambda containers will download on first request."
  fi
}

warm_cache_copy() {
  if [[ ! -d "$CACHE_DIR/models--Qdrant--bge-large-en-v1.5-onnx/snapshots" ]]; then
    return 0
  fi
  if ls "$CACHE_DIR"/models--Qdrant--bge-large-en-v1.5-onnx/blobs/*.incomplete >/dev/null 2>&1; then
    echo "  WARN: Host FastEmbed cache has incomplete blobs; skipping docker cp."
    return 0
  fi
  for cid in $(docker ps --filter "ancestor=public.ecr.aws/lambda/python:3.12-rapid-x86_64" -q); do
    mount_src="$(docker inspect --format '{{range .Mounts}}{{.Source}}{{end}}' "$cid" 2>/dev/null || true)"
    if [[ "$mount_src" != *"/IngestFunction"* && "$mount_src" != *"/RunFunction"* ]]; then
      continue
    fi
    if ! docker exec "$cid" python3 -c "import glob, os, sys; ms = glob.glob('/tmp/fastembed_cache/models--Qdrant--bge-large-en-v1.5-onnx/snapshots/*/model*.onnx'); ok = any(os.path.exists(p) and os.path.getsize(p) > 500_000_000 for p in ms) and not glob.glob('/tmp/fastembed_cache/models--Qdrant--bge-large-en-v1.5-onnx/blobs/*.incomplete'); sys.exit(0 if ok else 1)" >/dev/null 2>&1; then
      echo "  Copying FastEmbed cache into ${mount_src##*/} (${cid:0:12})..."
      docker exec "$cid" rm -rf /tmp/fastembed_cache >/dev/null 2>&1 || true
      docker cp "$CACHE_DIR" "$cid:/tmp/fastembed_cache" >/dev/null 2>&1 || true
    fi
  done
}

if [[ "${WARM_CACHE:-1}" == "1" ]]; then
  ensure_host_cache
  echo "[Multi-Format Validator] Pre-warming FastEmbed cache in Lambda containers (if any)..."
  warm_cache_copy
fi

if ! curl -sf http://127.0.0.1:5173/ >/dev/null 2>&1; then
  echo "[Multi-Format Validator] Starting Vite dev server (:5173)..."
  (
    cd "$ROOT_DIR/frontend"
    nohup npm run dev -- --host 127.0.0.1 --port 5173 >/tmp/multi-format-validator-frontend.log 2>&1 &
    echo "frontend:$!" >> "$PID_FILE"
  )
  for i in $(seq 1 15); do
    if curl -sf http://127.0.0.1:5173/ >/dev/null 2>&1; then
      echo "  Frontend ready."
      break
    fi
    sleep 1
  done
else
  echo "[Multi-Format Validator] Frontend already running on :5173."
fi

echo ""
echo "Multi-Format Validator stack is ready:"
echo "  UI:        http://127.0.0.1:5173"
echo "  SAM API:   http://127.0.0.1:3000"
echo "  Worker:    http://127.0.0.1:8001/health"
echo "  OpenSearch:http://127.0.0.1:9200/_cat/indices?v"
echo "  Logs:      /tmp/multi-format-validator-{sam,worker,ollama,frontend}.log"
echo "  Stop:      ./scripts/stop_dev.sh"
