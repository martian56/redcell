FROM python:3.15-slim-bookworm AS embedding-model
COPY packages/core/redcell_core/embed_model.py /embed_model.py
RUN python /embed_model.py /opt/redcell/embed \
    && cp /usr/share/common-licenses/Apache-2.0 /opt/redcell/embed/all-MiniLM-L6-v2-int8/LICENSE

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
COPY packages/core/pyproject.toml ./packages/core/
COPY apps/api/pyproject.toml ./apps/api/
COPY apps/worker/pyproject.toml ./apps/worker/
RUN uv sync --frozen --no-install-workspace --group live

COPY --from=embedding-model /opt/redcell/embed /opt/redcell/embed
COPY packages/core ./packages/core
COPY apps/api ./apps/api
COPY docker/kali/VERSION ./docker/kali/VERSION
COPY docker/mobile/VERSION ./docker/mobile/VERSION
RUN uv sync --frozen --group live

ENV PATH="/app/.venv/bin:$PATH" \
    REDCELL_EMBED_CACHE=/opt/redcell/embed \
    REDCELL_EMBED_OFFLINE=true
ARG VERSION=dev
ENV REDCELL_VERSION=$VERSION
WORKDIR /app/apps/api
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
