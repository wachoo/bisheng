FROM digitalemployeeplatform-backend:dev-9415a694d
WORKDIR /app
COPY uv.lock pyproject.toml /tmp/biam-lock/
RUN cmp uv.lock /tmp/biam-lock/uv.lock && cmp pyproject.toml /tmp/biam-lock/pyproject.toml \
    && rm -rf bisheng bisheng_langchain scripts test
COPY . .
