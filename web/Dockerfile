# Multi-stage build for ORBI-ARCH Web (build context = repo root).
FROM node:22-slim AS ui-builder
WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN npm ci --prefix /app/frontend

COPY web/ui/package.json web/ui/package-lock.json ./web/ui/
RUN npm ci --prefix /app/web/ui

COPY frontend/src ./frontend/src
COPY web/ui ./web/ui
RUN npm run build --prefix /app/web/ui

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/app/backend \
    ORBI_TREESITTER_CACHE=/opt/orbi-treesitter

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/orbi ./backend/orbi
COPY web/server ./web/server

RUN mkdir -p /opt/orbi-treesitter && \
    python -c "from pathlib import Path; from orbi.lang_packs import PACK_CATALOG, is_pack_installed; from web.server.worker import install_all_language_packs; cache = Path('/opt/orbi-treesitter'); install_all_language_packs(str(cache)); missing = [p['id'] for p in PACK_CATALOG if not is_pack_installed(p['id'], cache_dir=cache)]; assert not missing, f'Missing packs: {missing}'; print(f'Pre-baked {len(PACK_CATALOG)} language packs')" && \
    chmod -R a+rX /opt/orbi-treesitter

COPY --from=ui-builder /app/web/ui/dist /app/web/ui/dist
COPY --from=ui-builder /app/web/ui/dist/demos /app/web/ui/public/demos

RUN useradd --create-home --shell /usr/sbin/nologin orbi
USER orbi

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn web.server.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --limit-concurrency 100"]
