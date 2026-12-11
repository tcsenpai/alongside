# --- web build ---
FROM oven/bun:1@sha256:3aa040e5445efa09d75bb428a64ba50db13e2b3ac9b6b0c7f145615f62b2ee18 AS web
WORKDIR /app
COPY shared ./shared
COPY web/package.json web/bun.lock ./web/
RUN cd web && bun install --frozen-lockfile
COPY web ./web
RUN cd web && bun run build

# --- server ---
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca
WORKDIR /app
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY server/alongside_server ./alongside_server
COPY --from=web /app/web/dist ./web-dist
RUN useradd --system --uid 10001 cc && mkdir /data && chown cc /data
USER cc
ENV CC_WEB_DIST=/app/web-dist CC_DB=/data/cc.sqlite PATH="/app/.venv/bin:$PATH"
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"
CMD ["uvicorn", "alongside_server.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--ws-max-size", "4096"]
