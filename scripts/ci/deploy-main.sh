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
#   5) cd docker       && docker compose --env-file .env -f docker-compose.yml \
#                          exec frontend nginx -s reload
#
# 与手工流程的差异（为了让发布可重复、可无人值守）：
#   * 用 fetch + checkout -f -B 取代 pull：部署目录是远端分支的镜像，本地改动一律丢弃。
#     git 的 checkout 是 unlink + 新建文件，正在运行的脚本读的是旧 inode，不会被写坏。
#   * 构建完成后把镜像 tag 写回 docker/.env（BISHENG_BACKEND_IMAGE / BISHENG_FRONTEND_IMAGE），
#     写入前先备份 .env，再用 docker compose config 校验插值是否完整。
#   * 镜像 ID 与运行中容器一致的服务不重建，避免每次发布都无谓重启 backend。
#   * flock 串行化并发发布（CI 与人工同时操作时后到者直接失败）。
#
# 用法：
#   bash scripts/ci/deploy-main.sh                     # 拉 origin/main → 构建 → 发布
#   IMAGE_TAG=v3.0.2 bash scripts/ci/deploy-main.sh    # 固定镜像 tag（覆盖发布）
#   SKIP_GIT_SYNC=1 bash scripts/ci/deploy-main.sh     # 用当前目录代码（本地调试）
#
# 环境变量：
#   APP_DIR         部署目录（git clone 位置）   默认 /Data1/app/digitalemployeeplatform
#   DEPLOY_BRANCH   发布分支                     默认 main
#   DEPLOY_REMOTE   远端名                       默认 origin
#   DEPLOY_FETCH_URL 拉取代码的仓库地址（含凭据） 默认 CI 下取 CI_REPOSITORY_URL
#   VERSION         镜像 tag 前缀                默认 v3.0.2
#   IMAGE_TAG       完整镜像 tag                 默认 <VERSION>-<CI_COMMIT_SHORT_SHA 或时间戳>
#   SKIP_GIT_SYNC   1 = 跳过 git 同步            默认 0
#   LOCK_FILE       并发锁文件                   默认 /tmp/bisheng-deploy.lock
# =============================================================================
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/Data1/app/digitalemployeeplatform}"
DEPLOY_BRANCH="${DEPLOY_BRANCH:-main}"
DEPLOY_REMOTE="${DEPLOY_REMOTE:-origin}"
VERSION="${VERSION:-v3.0.2}"
SKIP_GIT_SYNC="${SKIP_GIT_SYNC:-0}"
LOCK_FILE="${LOCK_FILE:-/tmp/bisheng-deploy.lock}"

if [[ -z "${IMAGE_TAG:-}" ]]; then
  if [[ -n "${CI_COMMIT_SHORT_SHA:-}" ]]; then
    IMAGE_TAG="${VERSION}-${CI_COMMIT_SHORT_SHA}"
  else
    IMAGE_TAG="${VERSION}-$(date +%Y%m%d-%H%M%S)"
  fi
fi

BACKEND_IMAGE="bisheng-backend:${IMAGE_TAG}"
FRONTEND_IMAGE="bisheng-frontend:${IMAGE_TAG}"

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

docker compose version >/dev/null 2>&1 \
  || die "需要 docker compose v2（'docker compose' 子命令）；docker-compose v1 不支持 --env-file 写法"
docker info >/dev/null 2>&1 \
  || die "无法连接 Docker daemon（检查服务是否启动、当前用户是否在 docker 组：usermod -aG docker <user>）"

[[ -d "$APP_DIR" ]] || die "部署目录不存在：$APP_DIR"
[[ -f "$COMPOSE_FILE" ]] || die "compose 文件不存在：$COMPOSE_FILE"
[[ -f "$ENV_FILE" ]] || die "缺少 $ENV_FILE（先按 docker/.env.example 创建并填写）"
[[ -d "$APP_DIR/src/backend" ]] || die "缺少后端源码目录：$APP_DIR/src/backend"
[[ -d "$APP_DIR/src/frontend" ]] || die "缺少前端源码目录：$APP_DIR/src/frontend"

# 部署目录必须对运行 runner 的用户可写：fetch 写 .git/FETCH_HEAD，checkout -f 改工作区，发布写回 .env。
# 常见于部署目录曾被 root 克隆/操作过，runner 用户只剩只读权限（git 报 “无法打开 .git/FETCH_HEAD：权限不够”）。
if [[ "$SKIP_GIT_SYNC" != "1" ]]; then
  if [[ ! -w "$APP_DIR" || ! -w "$APP_DIR/.git" ]]; then
    die "部署目录不可写：$APP_DIR 属主 $(stat -c '%U:%G' "$APP_DIR" 2>/dev/null || echo 未知)，当前用户 $(id -un)。在部署机执行：sudo chown -R $(id -un):$(id -gn) $APP_DIR（docker/data 下的 bind mount 需先记录并恢复原属主，见 docs/ci-cd-main-deploy.md）"
  fi
fi
[[ -w "$COMPOSE_DIR" ]] || die "docker 目录不可写：$COMPOSE_DIR（发布要写回 .env），属主 $(stat -c '%U:%G' "$COMPOSE_DIR" 2>/dev/null || echo 未知)，当前用户 $(id -un)"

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
else
  warn "SKIP_GIT_SYNC=1：使用 $APP_DIR 当前代码"
fi
COMMIT="$(app_git rev-parse --short HEAD)"
info "部署 commit：${COMMIT}"

# ─── 2. 构建镜像 ─────────────────────────────────────────────────────────────
build_image() {
  local image="$1" context="$2" started=$SECONDS
  info "构建 ${image}（上下文 ${context}）"
  docker build -t "$image" "$context"
  info "构建完成 ${image}，耗时 $((SECONDS - started))s"
}

build_image "$BACKEND_IMAGE" "$APP_DIR/src/backend"
build_image "$FRONTEND_IMAGE" "$APP_DIR/src/frontend"

# ─── 3. 写回 docker/.env ────────────────────────────────────────────────────
env_backup="${ENV_FILE}.bak-$(date +%Y%m%d-%H%M%S)"
cp -p "$ENV_FILE" "$env_backup"
info "已备份 .env → ${env_backup}"

temporary_env="$(mktemp "${ENV_FILE}.XXXXXX")"
if ! awk -v backend="$BACKEND_IMAGE" -v frontend="$FRONTEND_IMAGE" '
    BEGIN {
      values["BISHENG_BACKEND_IMAGE"] = backend
      values["BISHENG_FRONTEND_IMAGE"] = frontend
    }
    {
      key = $0
      sub(/=.*/, "", key)
      sub(/^[[:space:]]*(export[[:space:]]+)?/, "", key)
      sub(/[[:space:]]+$/, "", key)
      if (key in values) {
        if (!seen[key]++) print key "=" values[key]
      } else print
    }
    END {
      for (key in values) if (!seen[key]) print key "=" values[key]
    }
  ' "$ENV_FILE" > "$temporary_env"; then
  rm -f "$temporary_env"
  die "写入 .env 失败，原文件未改动"
fi
chmod --reference="$ENV_FILE" "$temporary_env" 2>/dev/null || chmod 600 "$temporary_env"
mv "$temporary_env" "$ENV_FILE"
info "镜像版本已写入 .env："
info "  BISHENG_BACKEND_IMAGE=${BACKEND_IMAGE}"
info "  BISHENG_FRONTEND_IMAGE=${FRONTEND_IMAGE}"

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

# ─── 5. 重载 nginx ───────────────────────────────────────────────────────────
nginx_reloaded=0
for attempt in 1 2 3; do
  if compose exec -T frontend nginx -s reload; then
    nginx_reloaded=1
    break
  fi
  if (( attempt < 3 )); then
    warn "nginx reload 第 ${attempt} 次失败，5s 后重试"
    sleep 5
  fi
done
[[ "$nginx_reloaded" == "1" ]] || die "docker compose exec frontend nginx -s reload 失败"

# ─── 6. 汇总 ─────────────────────────────────────────────────────────────────
compose ps backend frontend backend_worker

info "✅ 部署完成"
info "   commit   ${COMMIT}"
info "   backend  ${BACKEND_IMAGE}"
info "   frontend ${FRONTEND_IMAGE}"
