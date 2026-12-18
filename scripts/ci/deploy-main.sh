#!/usr/bin/env bash
# =============================================================================
# BiSheng 主分支部署脚本（CentOS 7/8/9）
#
# 等价于手工发布流程：
#   1) cd src/backend  && git pull origin main:main
#   2) cd src/backend  && docker build -t bisheng-backend:<tag> .
#   3) cd src/frontend && docker build -t bisheng-frontend:<tag> .
#   4) cd docker       && docker compose --env-file .env -f docker-compose.yml \
#                          up -d backend frontend backend_worker
#   5) 检查并重载内外两层 Nginx，通过外层代理验证工作台和版本接口。
#
# 与手工流程的差异（为了让发布可重复、可无人值守）：
#   * 用 fetch + checkout -f -B 取代 pull：部署目录是远端分支的镜像，本地改动一律丢弃。
#     git 的 checkout 是 unlink + 新建文件，正在运行的脚本读的是旧 inode，不会被写坏。
#   * 镜像 tag 沿用 docker/.env 里的 BISHENG_BACKEND_IMAGE / BISHENG_FRONTEND_IMAGE，
#     不生成 <version>-<sha> 这类一次性 tag，也不修改 .env。tag 后缀由 VERSION 指定
#     （bisheng-backend:${VERSION} / bisheng-frontend:${VERSION}）；.env 里可以直接写
#     `BISHENG_BACKEND_IMAGE=bisheng-backend:${VERSION}`，脚本按 Compose 的插值规则展开
#     （环境变量 VERSION 优先，其次 .env 里定义的 VERSION）。
#     构建前把当前镜像另存为 <image>-prev（只保留最近一次），回滚时把 -prev tag 回原 tag 即可。
#   * 镜像 ID 与运行中容器一致的服务不重建，避免每次发布都无谓重启 backend。
#   * flock 串行化并发发布（CI 与人工同时操作时后到者直接失败）。
#
# 用法：
#   bash scripts/ci/deploy-main.sh                     # 拉 origin/main → 构建 → 发布
#   VERSION=v3.1.0 bash scripts/ci/deploy-main.sh      # 覆盖 tag 后缀（需与 .env 一致）
#   SKIP_GIT_SYNC=1 bash scripts/ci/deploy-main.sh     # 用当前目录代码（本地调试）
#
# 环境变量：
#   APP_DIR         部署目录（git clone 位置）   默认 /Data1/app/g-work
#   DEPLOY_BRANCH   发布分支                     默认 main
#   DEPLOY_REMOTE   远端名                       默认 origin
#   DEPLOY_FETCH_URL 拉取代码的仓库地址（含凭据） 默认 CI 下取 CI_REPOSITORY_URL
#   VERSION         前后端镜像 tag 后缀          默认取 docker/.env 的 VERSION；环境变量优先
#   SKIP_GIT_SYNC   1 = 跳过 git 同步            默认 0
#   LOCK_FILE       并发锁文件                   默认 /tmp/bisheng-deploy.lock
#   PRESERVE_PATHS  同步代码时保留的本地文件（空格分隔，相对部署目录）
#   HEALTHCHECK_SCHEME  外层代理检查协议          默认 http
#   HEALTHCHECK_PORT    外层代理检查端口          默认 80
#   HEALTHCHECK_HOST    外层代理检查 Host 头     默认 gylai.cggc.cn
#   HEALTHCHECK_INSECURE 1 = curl 跳过证书校验    默认 0
# =============================================================================
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/Data1/app/g-work}"
DEPLOY_BRANCH="${DEPLOY_BRANCH:-main}"
DEPLOY_REMOTE="${DEPLOY_REMOTE:-origin}"
SKIP_GIT_SYNC="${SKIP_GIT_SYNC:-0}"
LOCK_FILE="${LOCK_FILE:-/tmp/bisheng-deploy.lock}"
PRESERVE_PATHS="${PRESERVE_PATHS:-}"
HEALTHCHECK_SCHEME="${HEALTHCHECK_SCHEME:-http}"
HEALTHCHECK_PORT="${HEALTHCHECK_PORT:-80}"
HEALTHCHECK_HOST="${HEALTHCHECK_HOST:-gylai.cggc.cn}"
HEALTHCHECK_INSECURE="${HEALTHCHECK_INSECURE:-0}"

COMPOSE_DIR="${APP_DIR}/docker"
COMPOSE_FILE="${COMPOSE_DIR}/docker-compose.yml"
ENV_FILE="${COMPOSE_DIR}/.env"

BACKEND_CONTAINER="bisheng-backend"
WORKER_CONTAINER="bisheng-backend-worker"
FRONTEND_CONTAINER="bisheng-frontend"

# ─── 日志 ────────────────────────────────────────────────────────────────────
ts()    { date '+%F %T'; }
info()  { printf '%s [INFO]  %s\n' "$(ts)" "$*"; }
warn()  { printf '%s [WARN]  %s\n' "$(ts)" "$*" >&2; }
error() { printf '%s [ERROR] %s\n' "$(ts)" "$*" >&2; }
die()   { error "$*"; exit 1; }
trap 'die "命令失败（第 ${LINENO} 行）：${BASH_COMMAND}"' ERR

# ─── 前置检查 ────────────────────────────────────────────────────────────────
require() { command -v "$1" >/dev/null 2>&1 || die "缺少命令：$1"; }
require docker
require git
require awk
require curl

docker compose version >/dev/null 2>&1 \
  || die "需要 docker compose v2（'docker compose' 子命令）；docker-compose v1 不支持 --env-file 写法"
docker info >/dev/null 2>&1 \
  || die "无法连接 Docker daemon（检查服务是否启动、当前用户是否在 docker 组：usermod -aG docker <user>）"

[[ -d "$APP_DIR" ]] || die "部署目录不存在：$APP_DIR"
[[ -f "$COMPOSE_FILE" ]] || die "compose 文件不存在：$COMPOSE_FILE"
[[ -f "$ENV_FILE" ]] || die "缺少 $ENV_FILE（先按 docker/.env.example 创建并填写）"
[[ -d "$APP_DIR/src/backend" ]] || die "缺少后端源码目录：$APP_DIR/src/backend"
[[ -d "$APP_DIR/src/frontend" ]] || die "缺少前端源码目录：$APP_DIR/src/frontend"

# 部署目录必须对运行 runner 的用户可写：fetch 写 .git/FETCH_HEAD，checkout -f 改工作区。
# 常见于部署目录曾被 root 克隆/操作过，runner 用户只剩只读权限（git 报 “无法打开 .git/FETCH_HEAD：权限不够”）。
if [[ "$SKIP_GIT_SYNC" != "1" ]]; then
  if [[ ! -w "$APP_DIR" || ! -w "$APP_DIR/.git" ]]; then
    die "部署目录不可写：$APP_DIR 属主 $(stat -c '%U:%G' "$APP_DIR" 2>/dev/null || echo 未知)，当前用户 $(id -un)。在部署机执行：sudo chown -R $(id -un):$(id -gn) $APP_DIR（docker/data 下的 bind mount 需先记录并恢复原属主，见 docs/ci-cd-main-deploy.md）"
  fi
fi

# 镜像仓库名与 tag 后缀取自 docker/.env；.env 里的 ${VERSION} 按 Compose 的插值规则展开
env_value() {
  local key="$1" line value
  line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${key}=" "$ENV_FILE" | tail -n 1 || true)"
  [[ -n "$line" ]] || return 1
  value="${line#*=}"
  value="${value%\"}"; value="${value#\"}"
  value="${value%\'}"; value="${value#\'}"
  printf '%s' "$value"
}
image_repo() {
  local ref="$1" last="${1##*/}"
  if [[ "$last" == *:* ]]; then printf '%s' "${ref%:*}"; else printf '%s' "$ref"; fi
}
expand_version() {
  printf '%s' "${1//\$\{VERSION\}/$EFFECTIVE_VERSION}"
}

# 与 Compose 的 .env 插值优先级一致：进程环境变量 VERSION（CI Variables）优先，其次 .env 里的 VERSION
ENV_VERSION="$(env_value VERSION || true)"
RAW_BACKEND_IMAGE="$(env_value BISHENG_BACKEND_IMAGE || true)"
RAW_FRONTEND_IMAGE="$(env_value BISHENG_FRONTEND_IMAGE || true)"

if [[ -n "${VERSION:-}" ]]; then
  VERSION_SOURCE="env"
  EFFECTIVE_VERSION="$VERSION"
  if [[ -n "$ENV_VERSION" && "$ENV_VERSION" != "$VERSION" ]]; then
    warn "环境变量 VERSION=${VERSION} 会覆盖 docker/.env 里的 VERSION=${ENV_VERSION}（与 docker compose 的插值行为一致）"
  fi
elif [[ -n "$ENV_VERSION" ]]; then
  VERSION_SOURCE="file"
  EFFECTIVE_VERSION="$ENV_VERSION"
else
  die "未确定镜像版本：请在 docker/.env 里定义 VERSION=... 或通过环境变量 VERSION 传入"
fi
VERSION="$EFFECTIVE_VERSION"

# docker compose 解析 .env 里的 ${VERSION} 时，若进程环境里没有 VERSION，只能引用同文件里前面定义的值；
# 这里提前拦截顺序错误，避免脚本按 vX 构建、compose 却展开成空
if [[ "$VERSION_SOURCE" == "file" ]]; then
  version_line="$(grep -nE '^[[:space:]]*(export[[:space:]]+)?VERSION=' "$ENV_FILE" | tail -n 1 | cut -d: -f1 || true)"
  check_ref_order() {
    local raw="$1" key="$2" ref_line
    [[ "$raw" == *'${VERSION}'* ]] || return 0
    ref_line="$(grep -nE "^[[:space:]]*(export[[:space:]]+)?${key}=" "$ENV_FILE" | tail -n 1 | cut -d: -f1 || true)"
    [[ -n "$version_line" && -n "$ref_line" && "$version_line" -lt "$ref_line" ]] \
      || die "docker/.env 里的 VERSION 必须定义在 ${key} 之前（${key} 引用了 \${VERSION}，docker compose 按顺序插值，否则会展开为空）"
  }
  check_ref_order "$RAW_BACKEND_IMAGE" BISHENG_BACKEND_IMAGE
  check_ref_order "$RAW_FRONTEND_IMAGE" BISHENG_FRONTEND_IMAGE
fi

ENV_BACKEND_IMAGE="$(expand_version "$RAW_BACKEND_IMAGE")"
ENV_FRONTEND_IMAGE="$(expand_version "$RAW_FRONTEND_IMAGE")"
[[ -n "$ENV_BACKEND_IMAGE" ]] || die "docker/.env 缺少 BISHENG_BACKEND_IMAGE"
[[ -n "$ENV_FRONTEND_IMAGE" ]] || die "docker/.env 缺少 BISHENG_FRONTEND_IMAGE"
BACKEND_IMAGE="$(image_repo "$ENV_BACKEND_IMAGE"):${VERSION}"
FRONTEND_IMAGE="$(image_repo "$ENV_FRONTEND_IMAGE"):${VERSION}"
if [[ "$BACKEND_IMAGE" != "$ENV_BACKEND_IMAGE" || "$FRONTEND_IMAGE" != "$ENV_FRONTEND_IMAGE" ]]; then
  die "VERSION=${VERSION} 与 docker/.env 的镜像 tag 不一致：.env 展开后为 ${ENV_BACKEND_IMAGE} / ${ENV_FRONTEND_IMAGE}。请让 VERSION 与 .env 一致，或把 .env 里的镜像写成 <repo>:${VERSION}"
fi

# 前端 Dockerfile 用 RUN --mount=type=cache 缓存 pnpm store，需要 BuildKit。
export DOCKER_BUILDKIT="${DOCKER_BUILDKIT:-1}"

# ─── 并发保护 ────────────────────────────────────────────────────────────────
if command -v flock >/dev/null 2>&1; then
  exec 9>"$LOCK_FILE"
  flock -n 9 || die "已有部署正在运行（锁：$LOCK_FILE）；如确认无进程，删除该文件后重试"
else
  warn "未找到 flock，跳过并发保护"
fi

compose() { docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"; }

# CentOS 7 自带 git 1.8.3，没有 `git -C`（1.8.5 才加入），统一用子 shell 进入部署目录
app_git() { ( cd "$APP_DIR" && git "$@" ); }

# ─── 1. 同步代码 ─────────────────────────────────────────────────────────────
if [[ "$SKIP_GIT_SYNC" != "1" ]]; then
  [[ -d "$APP_DIR/.git" ]] || die "$APP_DIR 不是 git 仓库（或用 SKIP_GIT_SYNC=1 跳过同步）"
  info "同步代码：${DEPLOY_REMOTE}/${DEPLOY_BRANCH}（部署目录本地改动会被丢弃）"
  preserve_dir=""
  if [[ -n "$PRESERVE_PATHS" ]]; then
    preserve_dir="$(mktemp -d)"
    for path in $PRESERVE_PATHS; do
      if [[ -f "$APP_DIR/$path" ]]; then
        mkdir -p "$preserve_dir/$(dirname "$path")"
        cp -p "$APP_DIR/$path" "$preserve_dir/$path"
      fi
    done
  fi
  # 部署目录的 origin 若是 HTTP，通常没有凭据；job 里没有 TTY，git 无法交互输入用户名/密码。
  # CI 环境优先使用 CI_REPOSITORY_URL（内含 gitlab-ci-token），手工执行时可显式设置 DEPLOY_FETCH_URL。
  fetch_url="${DEPLOY_FETCH_URL:-${CI_REPOSITORY_URL:-}}"
  if [[ -n "$fetch_url" ]]; then
    info "拉取地址使用 CI 注入的仓库地址（含凭据，不打印）"
    app_git fetch --prune "$fetch_url" \
      "+refs/heads/${DEPLOY_BRANCH}:refs/remotes/${DEPLOY_REMOTE}/${DEPLOY_BRANCH}" \
      || die "拉取代码失败：CI 注入的仓库地址不可用；手工执行请设置 DEPLOY_FETCH_URL"
  else
    app_git fetch --prune "$DEPLOY_REMOTE" \
      "+refs/heads/${DEPLOY_BRANCH}:refs/remotes/${DEPLOY_REMOTE}/${DEPLOY_BRANCH}" \
      || die "拉取代码失败：$APP_DIR 的 $DEPLOY_REMOTE 是 HTTP 且没有凭据。手工执行请设置 DEPLOY_FETCH_URL，或给 origin 配置 deploy token（见 docs/ci-cd-main-deploy.md）"
  fi
  app_git checkout -f -B "$DEPLOY_BRANCH" "${DEPLOY_REMOTE}/${DEPLOY_BRANCH}"
  if [[ -n "$preserve_dir" ]]; then
    for path in $PRESERVE_PATHS; do
      if [[ -f "$preserve_dir/$path" ]]; then
        mkdir -p "$APP_DIR/$(dirname "$path")"
        cp -p "$preserve_dir/$path" "$APP_DIR/$path"
        info "已保留部署机本地配置：$path"
      fi
    done
    rm -rf "$preserve_dir"
  fi
else
  warn "SKIP_GIT_SYNC=1：使用 $APP_DIR 当前代码"
fi
COMMIT="$(app_git rev-parse --short HEAD)"
info "部署 commit：${COMMIT}"

# ─── 2. 备份当前镜像并构建 ───────────────────────────────────────────────────
# 只保留最近一次：每次构建前把当前 tag 另存为 <image>-prev，旧的 -prev 自动成为悬空镜像
backup_image() {
  local image="$1" backup
  case "$image" in
    *:*) backup="${image}-prev" ;;
    *)   backup="${image}:latest-prev" ;;
  esac
  if docker image inspect "$image" >/dev/null 2>&1; then
    docker tag "$image" "$backup"
    info "已备份当前镜像 ${image} → ${backup}"
  else
    warn "本地没有 ${image}，跳过备份（首次发布）"
  fi
}

build_image() {
  local image="$1" context="$2" started=$SECONDS
  info "构建 ${image}（上下文 ${context}）"
  docker build -t "$image" "$context"
  info "构建完成 ${image}，耗时 $((SECONDS - started))s"
}

backup_image "$BACKEND_IMAGE"
backup_image "$FRONTEND_IMAGE"
build_image "$BACKEND_IMAGE" "$APP_DIR/src/backend"
build_image "$FRONTEND_IMAGE" "$APP_DIR/src/frontend"

# ─── 3. 校验 compose 配置（.env 不变，tag 已在 .env 里）──────────────────────
compose config -q || die "docker compose 配置校验失败，请检查 $ENV_FILE"

# ─── 4. 启动服务 ─────────────────────────────────────────────────────────────
image_id()         { docker image inspect --format '{{.Id}}' "$1"; }
container_image_id() { docker inspect --format '{{.Image}}' "$1" 2>/dev/null || true; }

new_backend_id="$(image_id "$BACKEND_IMAGE")"
new_frontend_id="$(image_id "$FRONTEND_IMAGE")"

recreate=false
if [[ "$(container_image_id "$BACKEND_CONTAINER")" != "$new_backend_id" ]]; then recreate=true; fi
if [[ "$(container_image_id "$WORKER_CONTAINER")" != "$new_backend_id" ]]; then recreate=true; fi
if [[ "$(container_image_id "$FRONTEND_CONTAINER")" != "$new_frontend_id" ]]; then recreate=true; fi

if [[ "$recreate" == "true" ]]; then
  info "镜像已更新，重建 backend / backend_worker / frontend"
  compose up -d --force-recreate backend frontend backend_worker
else
  info "镜像未变化，仅确保服务处于运行状态"
  compose up -d backend frontend backend_worker
fi

# ─── 5. 重载两层 nginx ──────────────────────────────────────────────────────
# 外层代理属于独立的 Compose 项目。前端重建后必须让它重新解析 frontend:3001。
reload_nginx() {
  local container="$1" attempt
  for attempt in 1 2 3; do
    if docker exec "$container" nginx -t && docker exec "$container" nginx -s reload; then
      info "已向 $container 发送 nginx 重载信号"
      return 0
    fi
    if (( attempt < 3 )); then
      warn "$container 检查或重载失败，5s 后重试"
      sleep 5
    fi
  done
  die "$container nginx 检查或重载失败"
}

reload_nginx "$FRONTEND_CONTAINER"
reload_nginx bisheng-tls-proxy

# 信号发送成功时，新进程可能还未接管请求，后端也可能仍在启动。
# 经外层代理和正式 Host 验证两层转发，不能只检查前端直连端口 3001。
check_entry() {
  local path="$1" status curl_opts=(-sS --max-time 5 -o /dev/null -w '%{http_code}')
  [[ "$HEALTHCHECK_INSECURE" == "1" ]] && curl_opts+=(-k)
  status="$(curl --noproxy '*' "${curl_opts[@]}" \
    -H "Host: $HEALTHCHECK_HOST" \
    "${HEALTHCHECK_SCHEME}://127.0.0.1:${HEALTHCHECK_PORT}${path}")" || return 1
  if [[ "$status" != 200 ]]; then
    warn "外层代理 $path 返回 HTTP $status"
    return 1
  fi
}

for attempt in {1..30}; do
  if check_entry /workspace/ && check_entry /api/v1/version; then
    info "外层代理工作台和版本接口均返回 HTTP 200"
    break
  fi
  if (( attempt == 30 )); then
    die "重载后工作台或版本接口仍不可用，请检查两层 nginx 和后端日志"
  fi
  sleep 5
done

# ─── 6. 汇总 ─────────────────────────────────────────────────────────────────
compose ps backend frontend backend_worker

info "✅ 部署完成"
info "   commit   ${COMMIT}"
info "   backend  ${BACKEND_IMAGE}"
info "   frontend ${FRONTEND_IMAGE}"
