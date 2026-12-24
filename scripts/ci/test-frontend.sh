#!/usr/bin/env bash
# Run targeted frontend regression tests, type checks and i18n checks.
# Uses the Node image already required by the frontend Dockerfile; the pnpm
# store is cached on the runner so repeat runs do not re-download packages.
set -Eeuo pipefail

REPO_DIR="${CI_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
FRONTEND_DIR="$REPO_DIR/src/frontend"
IMAGE="${FRONTEND_TEST_IMAGE:-node:20-alpine}"
CACHE_ROOT="${CI_TEST_CACHE_DIR:-/tmp/gwork-ci-cache-${CI_PROJECT_ID:-gwork}}"

command -v docker >/dev/null 2>&1 || { echo "docker is required for frontend tests" >&2; exit 1; }
[[ -d "$FRONTEND_DIR" ]] || { echo "frontend source not found: $FRONTEND_DIR" >&2; exit 1; }
mkdir -p "$CACHE_ROOT/pnpm" "$CACHE_ROOT/corepack"

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -e COREPACK_HOME=/tmp/corepack \
  -e CI=true \
  -v "$FRONTEND_DIR:/app" \
  -v "$CACHE_ROOT/pnpm:/pnpm-store" \
  -v "$CACHE_ROOT/corepack:/tmp/corepack" \
  -w /app \
  "$IMAGE" \
  sh -c '
set -eu
mkdir -p /tmp/bin
export PATH=/tmp/bin:$PATH
corepack enable --install-directory /tmp/bin
corepack prepare pnpm@9.15.9 --activate
pnpm config set store-dir /pnpm-store
sh scripts/install-deps.sh --frozen-lockfile

# jsdom optionally requires canvas; stale/incompatible native bindings break
# Jest before tests start. Removing the package makes jsdom fall back cleanly.
rm -rf node_modules/.pnpm/canvas@*/node_modules/canvas

PLATFORM_CANDIDATES=(
  # 看板与 APP 下载
  src/pages/CompanyBoards/prototype/ActivityTokens.test.tsx
  src/test/clientDownloadAdmin.test.tsx
  src/test/clientDownloadPage.test.tsx
  # 权限隔离
  src/test/f048PermissionApi.test.ts
  # 登录入口
  src/pages/LoginPage/platformAuth.test.tsx
  src/utils/mobileWeChat.test.ts
  # 知识库链路
  src/test/f115KnowledgeCreation.test.tsx
  src/test/knowledgeSpaceContract.test.ts
)
PLATFORM_TESTS=""
for path in "${PLATFORM_CANDIDATES[@]}"; do
  if [ -f "platform/$path" ]; then PLATFORM_TESTS="$PLATFORM_TESTS $path"; else echo "skip missing platform test: platform/$path"; fi
done
[ -n "$PLATFORM_TESTS" ] || { echo "no platform tests matched this checkout" >&2; exit 1; }
# shellcheck disable=SC2086
pnpm --filter bisheng exec vitest run --maxWorkers=1 --minWorkers=1 $PLATFORM_TESTS

CLIENT_CANDIDATES=(
  # 对话生成文件下载
  src/components/Chat/attachments/GeneratedFileLink.test.tsx
  src/components/Chat/attachments/collectChatAttachments.test.ts
  src/components/Linsight/Artifacts/liveWorkspaceFiles.test.ts
  src/pages/appChat/components/ChatFile.test.tsx
  # 权限隔离
  src/hooks/useKnowledgeSpaceAccess.test.tsx
  # 登录入口
  src/utils/loginRedirect.test.ts
  src/hooks/authStartup.test.tsx
  # 知识库链路
  src/pages/knowledge/SpaceDetail/SearchResultPath.test.tsx
  src/pages/knowledge/home/vnext/KnowledgeHomePage.test.tsx
  src/pages/knowledge/SpaceDetail/CompoundSearchInput.errors.test.tsx
  src/api/knowledge.test.ts
  src/pages/knowledge/hooks/useFileManager.loading.test.ts
  src/pages/knowledge/hooks/useFileUpload.test.ts
)
CLIENT_TESTS=""
for path in "${CLIENT_CANDIDATES[@]}"; do
  if [ -f "client/$path" ]; then CLIENT_TESTS="$CLIENT_TESTS $path"; else echo "skip missing client test: client/$path"; fi
done
[ -n "$CLIENT_TESTS" ] || { echo "no client tests matched this checkout" >&2; exit 1; }
# pnpm strict layout does not hoist @babel/runtime or client test helpers for
# jest-transformed workspace sources; expose both to the resolver explicitly.
BABEL_RUNTIME="/app/node_modules/.pnpm/$(basename "$(find /app/node_modules/.pnpm -maxdepth 1 -type d -name "@babel+runtime@*" | head -n 1)")/node_modules"
# shellcheck disable=SC2086
NODE_ENV=development pnpm --filter bishengchat exec jest --ci --runInBand --coverage=false --silent \
  --modulePaths "$BABEL_RUNTIME" /app/client/node_modules -- $CLIENT_TESTS

pnpm --filter bisheng typecheck
pnpm --filter bishengchat typecheck
pnpm check-i18n
'
