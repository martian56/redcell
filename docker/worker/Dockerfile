FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS base

COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -sSL https://ngrok-agent.s3.amazonaws.com/ngrok.asc -o /etc/apt/trusted.gpg.d/ngrok.asc \
    && echo "deb https://ngrok-agent.s3.amazonaws.com buster main" > /etc/apt/sources.list.d/ngrok.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends ngrok \
    && rm -rf /var/lib/apt/lists/*

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1
WORKDIR /app

FROM python:3.12-slim-bookworm AS embedding-model
COPY packages/core/redcell_core/embed_model.py /embed_model.py
RUN python /embed_model.py /opt/redcell/embed \
    && cp /usr/share/common-licenses/Apache-2.0 /opt/redcell/embed/all-MiniLM-L6-v2-int8/LICENSE

FROM base

COPY pyproject.toml uv.lock .python-version ./
COPY packages/core/pyproject.toml ./packages/core/
COPY apps/api/pyproject.toml ./apps/api/
COPY apps/worker/pyproject.toml ./apps/worker/
RUN uv sync --frozen --no-install-workspace --group live

COPY --from=embedding-model /opt/redcell/embed /opt/redcell/embed
COPY packages/core ./packages/core
COPY apps/worker ./apps/worker
RUN uv sync --frozen --group live

ENV PATH="/app/.venv/bin:$PATH" \
    REDCELL_EMBED_CACHE=/opt/redcell/embed \
    REDCELL_EMBED_OFFLINE=true
ARG VERSION=dev
ENV REDCELL_VERSION=$VERSION
WORKDIR /app/apps/worker
CMD ["arq", "worker.settings.WorkerSettings"]
