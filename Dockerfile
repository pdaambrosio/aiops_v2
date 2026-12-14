FROM ghcr.io/astral-sh/uv:0.12.13 AS uv

FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl iproute2 iputils-ping net-tools procps \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY agents ./agents
COPY api ./api
COPY config ./config
COPY core ./core
COPY mcp_server ./mcp_server
COPY playbooks ./playbooks
COPY rag ./rag
COPY utils ./utils
COPY main.py ./

RUN useradd --create-home --uid 10001 aiops \
    && mkdir -p /app/.chroma \
    && chown -R aiops /app/.chroma

USER aiops

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${API_PORT:-8000}/health" || exit 1

CMD ["python", "-m", "api"]
