#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="/tmp/multi-format-validator-pids"

if [[ -f "$PID_FILE" ]]; then
  while IFS=: read -r name pid; do
    if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
      echo "[Multi-Format Validator] Stopping $name (pid $pid)..."
      kill "$pid" 2>/dev/null || true
    fi
  done < "$PID_FILE"
  rm -f "$PID_FILE"
else
  echo "[Multi-Format Validator] No PID file found at $PID_FILE."
fi

if [[ "${1:-}" == "--all" ]]; then
  echo "[Multi-Format Validator] Stopping OpenSearch via docker compose..."
  (cd "$ROOT_DIR" && docker compose down)
fi

echo "[Multi-Format Validator] Done."
