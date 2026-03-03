FROM node:20-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npx vite build

FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
RUN uv sync --frozen --no-dev

COPY --from=frontend-build /app/frontend/dist /app/frontend/dist

EXPOSE ${PORT:-8000}

CMD for f in db/migrations/*.sql; do echo "Applying $f ..."; psql "$DATABASE_URL" < "$f"; done \
    && uv run uvicorn api.app:app --host 0.0.0.0 --port ${PORT:-8000}
