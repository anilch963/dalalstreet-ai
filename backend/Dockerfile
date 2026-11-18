# syntax=docker/dockerfile:1.7
# Production backend image: one image for api, worker, every MCP server and the jobs
# (the command differs per container). Multi-stage, non-root, no build tools at runtime.
#
#   docker build -t backend .                         # base image (docker compose / dev)
#   docker build --build-arg EXTRAS="azure" -t backend .          # Azure (App Insights)
#   docker build --build-arg EXTRAS="azure rerank" -t backend .   # + cross-encoder (~1 GB)
#
# Migrations are NOT run on start-up: run `alembic upgrade head` as a separate step
# (docker compose `api` command / the Azure `migrate` Container Apps Job).

ARG PYTHON_IMAGE=python:3.12-slim-bookworm

# ---------- build: resolve the locked dependencies into /opt/venv ----------
FROM ${PYTHON_IMAGE} AS builder
COPY --from=ghcr.io/astral-sh/uv:0.10.5 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
ARG EXTRAS=""
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project \
      $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done)

# ---------- runtime ----------
FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home \
      --shell /usr/sbin/nologin app \
 && mkdir -p /data/filings /tmp/hf \
 && chown -R app:app /data /tmp/hf
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/tmp/hf \
    FILINGS_DIR=/data/filings
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY --chown=root:root alembic.ini ./
COPY --chown=root:root alembic ./alembic
COPY --chown=root:root app ./app
COPY --chown=root:root mcp_servers ./mcp_servers
# Code is root-owned and read-only for the app user; only /data and /tmp are writable.
USER 10001:10001
EXPOSE 8000
ARG GIT_SHA=unknown
ENV GIT_SHA=${GIT_SHA}
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
