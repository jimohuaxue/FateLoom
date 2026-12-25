FROM node:22-bookworm-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
COPY locales/ /app/locales/
RUN npm run build

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.16 /uv /bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
ARG FATELOOM_EDITION=full
RUN case "$FATELOOM_EDITION" in \
      writing) set -- ;; \
      full) set -- --extra simulation ;; \
      *) echo 'Choose writing or full' >&2; exit 2 ;; \
    esac && uv sync --locked --no-dev --no-install-project --no-cache --extra server "$@"
ENV PATH="/app/backend/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 FLASK_DEBUG=false
COPY backend/app/ ./app/
COPY backend/scripts/ ./scripts/
COPY backend/migrations/ ./migrations/
COPY backend/library.py ./
COPY locales/ /app/locales/
COPY --from=web /app/frontend/dist/ /app/frontend/dist/
COPY NOTICE LICENSE /app/
EXPOSE 5003
# The task registry belongs to one process. Threads handle simultaneous requests.
CMD ["waitress-serve", "--listen=0.0.0.0:5003", "--threads=8", "--call", "app:create_app"]
