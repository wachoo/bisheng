FROM node:20-alpine AS frontend_build
ARG BACKEND
WORKDIR /app
COPY . /app
# pnpm workspace build (registry comes from .npmrc; packageManager pins the version).
RUN corepack enable && corepack prepare pnpm@9.15.9 --activate
# Keep the pnpm store across builds: a transient CDN reset only re-fetches the
# missing packages instead of the whole dependency graph.
RUN pnpm config set store-dir /pnpm-store
RUN --mount=type=cache,id=bisheng-pnpm-store,target=/pnpm-store \
    cd /app && sh scripts/install-deps.sh --frozen-lockfile
RUN cd /app && pnpm --filter bisheng build && pnpm --filter bishengchat build

FROM nginx
COPY --from=frontend_build /app/platform/build/ /usr/share/nginx/html/platform
COPY --from=frontend_build /app/client/build/ /usr/share/nginx/html/client
COPY /nginx.conf /etc/nginx/conf.d/default.conf
COPY remote-dify-frame-policy.sh /docker-entrypoint.d/25-bisheng-remote-dify-frame-policy.sh
RUN chmod +x /docker-entrypoint.d/25-bisheng-remote-dify-frame-policy.sh
