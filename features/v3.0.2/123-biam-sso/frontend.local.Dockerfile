FROM local/company-boards-front-deps:9415a694d AS build
WORKDIR /app
COPY pnpm-lock.yaml /tmp/biam-lock.yaml
RUN cmp pnpm-lock.yaml /tmp/biam-lock.yaml \
    && find . -name node_modules -prune -o \( -type f -o -type l \) -exec rm -f {} +
COPY . .
RUN pnpm --filter bisheng build && pnpm --filter bishengchat build

FROM nginx:stable-alpine
COPY --from=build /app/platform/build /usr/share/nginx/html/platform
COPY --from=build /app/client/build /usr/share/nginx/html/client
