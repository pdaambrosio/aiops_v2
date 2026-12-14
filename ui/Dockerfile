FROM ghcr.io/astral-sh/uv:0.12.13 AS uv

FROM python:3.13-slim

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project

COPY app.py chainlit.md ./
COPY .chainlit/config.toml ./.chainlit/config.toml

RUN useradd --create-home --uid 10001 aiops && chown -R aiops /app

USER aiops

EXPOSE 8090

CMD ["chainlit", "run", "app.py", "--headless", "--host", "127.0.0.1", "--port", "8090"]
