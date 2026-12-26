FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /app
COPY server/pyproject.toml server/uv.lock server/README.md ./server/
COPY server/src ./server/src
COPY clients/agent/pyproject.toml clients/agent/README.md ./clients/agent/
COPY clients/agent/src ./clients/agent/src
RUN uv sync --project server --locked --no-dev
ENV SOMNIA_HOST=0.0.0.0
CMD ["server/.venv/bin/somnia-api"]
