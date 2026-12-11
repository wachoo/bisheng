#!/bin/sh
# Install workspace dependencies, rotating through npm mirrors when one resets.
#
# pnpm accepts only a single registry per install, so "rotation" means: try a
# mirror, and if the install fails (CDN reset, timeout), retry with the next
# one. The pnpm store is content-addressed, so a retry only fetches the
# packages that are still missing.
#
# Usage (from src/frontend):
#   sh scripts/install-deps.sh                    # --frozen-lockfile
#   sh scripts/install-deps.sh --frozen-lockfile --prefer-offline
#   BISHENG_NPM_REGISTRIES="https://a https://b" sh scripts/install-deps.sh
set -eu

cd "$(dirname "$0")/.."

# Override the order with BISHENG_NPM_REGISTRIES (space-separated).
registries="${BISHENG_NPM_REGISTRIES:-https://registry.npmmirror.com https://repo.huaweicloud.com/repository/npm/ https://mirrors.cloud.tencent.com/npm/ https://registry.npmjs.org/}"

install_args="$*"
[ -z "$install_args" ] && install_args="--frozen-lockfile"

for registry in $registries; do
    echo "[install-deps] pnpm install via $registry"
    # shellcheck disable=SC2086
    if pnpm install $install_args --registry="$registry"; then
        exit 0
    fi
    echo "[install-deps] $registry failed, trying the next mirror" >&2
done

echo "[install-deps] every mirror failed; check the network or BISHENG_NPM_REGISTRIES" >&2
exit 1
