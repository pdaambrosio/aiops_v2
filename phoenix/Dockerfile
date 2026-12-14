FROM python:3.13-slim

RUN pip install --no-cache-dir uv==0.12.13

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PHOENIX_HOST=0.0.0.0 \
    PHOENIX_PORT=6006 \
    PHOENIX_WORKING_DIR=/data

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project

RUN useradd --create-home --uid 10001 phoenix \
    && mkdir -p /data \
    && chown -R phoenix /data

USER phoenix

EXPOSE 6006

CMD ["phoenix", "serve"]
