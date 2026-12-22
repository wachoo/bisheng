#!/usr/bin/env bash
# Run the backend regression tests that guard recent platform changes.
# Kept in a Docker container so the shell deploy runner needs only Docker.
set -Eeuo pipefail

REPO_DIR="${CI_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
BACKEND_DIR="$REPO_DIR/src/backend"
IMAGE="${BACKEND_TEST_IMAGE:-dataelement/bisheng-backend:base.v11}"
CACHE_ROOT="${CI_TEST_CACHE_DIR:-/tmp/gwork-ci-cache-${CI_PROJECT_ID:-gwork}}"

command -v docker >/dev/null 2>&1 || { echo "docker is required for backend tests" >&2; exit 1; }
[[ -d "$BACKEND_DIR" ]] || { echo "backend source not found: $BACKEND_DIR" >&2; exit 1; }
mkdir -p "$CACHE_ROOT/uv"

# Feature tests are absent on older branches that predate the feature; only run
# the listed files present in this checkout.
TESTS=()
for path in \
  test/company_board/test_stream_tokens.py \
  test/company_board/test_repair_board_tokens.py \
  test/company_board/test_asset_context.py \
  test/knowledge/test_search_parent_paths.py \
  test/knowledge/rag/test_pdf_auto_split_loader.py \
  test/knowledge/rag/test_etl4lm_request_kwargs.py \
  test/knowledge/test_mineru_v4_pipeline.py \
  test/tool/test_web_search_xiaosu.py \
  test/database/test_alembic_single_head.py; do
  if [[ -f "$BACKEND_DIR/$path" ]]; then
    TESTS+=("$path")
  else
    echo "skip missing backend test: $path" >&2
  fi
done
(( ${#TESTS[@]} > 0 )) || { echo "no backend tests matched this checkout" >&2; exit 1; }

docker run --rm \
  -v "$BACKEND_DIR:/src:ro" \
  -v "$CACHE_ROOT/uv:/root/.cache/uv" \
  -w /src \
  -e PYTHONPATH=/src \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e BISHENG_GATEWAY_HMAC_SECRET=test-only \
  "$IMAGE" \
  sh -c '
set -eu
uv pip install --python /app/.venv/bin/python --quiet \
  pytest==9.0.3 pytest-asyncio==1.3.0 aiosqlite==0.21.0
/app/.venv/bin/python -m pytest -p no:cacheprovider -q "$@"
' _ "${TESTS[@]}"
