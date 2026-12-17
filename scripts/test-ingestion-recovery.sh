#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
project="hometech-recovery-$(date +%s)-$$"
RECOVERY_CONTROL_DIR=$(mktemp -d /tmp/hometech-recovery.XXXXXX)
RECOVERY_S3_PUBLIC_URL=http://127.0.0.1:1
export RECOVERY_CONTROL_DIR RECOVERY_S3_PUBLIC_URL
compose() { docker compose -p "$project" -f compose.recovery.yml "$@"; }
cleanup() {
  status=$?
  trap - EXIT HUP INT TERM
  if [ "$status" -ne 0 ]; then
    compose ps -a || true
    compose logs --no-color --tail=100 || true
  fi
  if compose down --volumes --remove-orphans --rmi local; then
    :
  else
    cleanup_status=$?
    printf 'Recovery project cleanup failed (exit %s).\n' "$cleanup_status" >&2
    if [ "$status" -eq 0 ]; then status=$cleanup_status; fi
  fi
  rm -rf "$RECOVERY_CONTROL_DIR"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
if [ ! -x backend/.venv/bin/pytest ]; then
  printf 'Install backend dependencies first: (cd backend && uv sync --frozen)\n' >&2
  exit 1
fi
compose build
compose up -d postgres seaweedfs qdrant
s3_address=$(compose port seaweedfs 8333)
postgres_address=$(compose port postgres 5432)
qdrant_address=$(compose port qdrant 6333)
RECOVERY_S3_PUBLIC_URL="http://$s3_address"
export RECOVERY_S3_PUBLIC_URL
compose up -d api worker worker-peer
api_address=$(compose port api 8000)
worker_id=$(compose ps -q worker)
mkdir -p "$RECOVERY_CONTROL_DIR/tokenizer-cache"
docker cp "$worker_id:/app/tokenizer-cache/." "$RECOVERY_CONTROL_DIR/tokenizer-cache"
backend/.venv/bin/python - "$api_address" <<'PY'
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

deadline = time.monotonic() + 120
while True:
    try:
        with urlopen(f"http://{sys.argv[1]}/api/health/ready", timeout=5) as response:
            if response.status == 200:
                break
    except (OSError, URLError):
        pass
    if time.monotonic() >= deadline:
        raise SystemExit("Timed out waiting for recovery API readiness")
    time.sleep(1)
PY
# Settings are isolated from the developer's .env and ambient model settings.
# Preserve Docker connection settings so the host tests can control this project.
env -i PATH="$PATH" HOME="$HOME" \
  DOCKER_HOST="${DOCKER_HOST:-}" DOCKER_CONTEXT="${DOCKER_CONTEXT:-}" \
  DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" \
  RECOVERY_PROJECT="$project" RECOVERY_CONTROL_DIR="$RECOVERY_CONTROL_DIR" \
  RECOVERY_S3_PUBLIC_URL="$RECOVERY_S3_PUBLIC_URL" \
  RECOVERY_API_URL="http://$api_address" \
  DATABASE_URL="postgresql+psycopg://hometech_app:hometech-app-local@$postgres_address/hometech" \
  S3_ENDPOINT_URL="$RECOVERY_S3_PUBLIC_URL" S3_PUBLIC_ENDPOINT_URL="$RECOVERY_S3_PUBLIC_URL" \
  S3_ACCESS_KEY=hometech S3_SECRET_KEY=hometech-local-secret S3_BUCKET=manuals \
  QDRANT_URL="http://$qdrant_address" OPENAI_API_KEY=offline-recovery-test \
  EMBEDDING_MODEL=recovery-offline INGESTION_LEASE_SECONDS=60 TRACING_ENABLED=false \
  TIKTOKEN_CACHE_DIR="$RECOVERY_CONTROL_DIR/tokenizer-cache" \
  backend/.venv/bin/pytest --run-recovery -raP backend/tests/recovery
