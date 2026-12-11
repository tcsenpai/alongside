# --- web build ---
FROM oven/bun:1 AS web
WORKDIR /app
COPY shared ./shared
COPY web/package.json web/bun.lock ./web/
RUN cd web && bun install --frozen-lockfile
COPY web ./web
RUN cd web && bun run build

# --- server ---
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /app
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY server/commoncinema_server ./commoncinema_server
COPY --from=web /app/web/dist ./web-dist
RUN useradd --system --uid 10001 cc && mkdir /data && chown cc /data
USER cc
ENV CC_WEB_DIST=/app/web-dist CC_DB=/data/cc.sqlite PATH="/app/.venv/bin:$PATH"
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/rooms/live', timeout=2)"
CMD ["uvicorn", "commoncinema_server.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
