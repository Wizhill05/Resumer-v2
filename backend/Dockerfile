# Multi-stage build using uv for maximum speed and small footprint
# Build context: repository root (docker build -f backend/Dockerfile .)
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

# Install system dependencies for weasyprint building
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Keep /app/backend + /app/packages/resumer-core layout so the editable path dependency resolves
WORKDIR /app/backend
COPY packages/resumer-core/pyproject.toml packages/resumer-core/uv.lock /app/packages/resumer-core/
COPY packages/resumer-core/src /app/packages/resumer-core/src
COPY backend/pyproject.toml backend/uv.lock /app/backend/
RUN uv sync --frozen --no-install-project --no-dev

# Final runtime stage
FROM python:3.12-slim-bookworm

WORKDIR /app/backend

# Copy virtual env from builder stage
COPY --from=builder /app/backend/.venv /app/backend/.venv
ENV PATH="/app/backend/.venv/bin:$PATH"

# Install system libraries needed by WeasyPrint (Cairo, Pango, GdkPixbuf, etc.) and fonts
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    shared-mime-info \
    fonts-open-sans \
    fonts-dejavu \
    fonts-liberation \
    cabextract \
    && rm -rf /var/lib/apt/lists/*

# Copy resumer-core at the exact same relative path as in builder
COPY packages/resumer-core/pyproject.toml /app/packages/resumer-core/pyproject.toml
COPY packages/resumer-core/src /app/packages/resumer-core/src
RUN mkdir -p /app/packages/resumer-core/src/resumer_core/templates/professional-sans/fonts \
    && cabextract -q -d /app/packages/resumer-core/src/resumer_core/templates/professional-sans/fonts \
       /app/packages/resumer-core/src/resumer_core/templates/professional-sans/arial32.exe

# Copy backend application source code
COPY backend/src/ /app/backend/src/
COPY backend/sample-resume/ /app/backend/sample-resume/
COPY backend/alembic/ /app/backend/alembic/
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/main.py /app/backend/main.py

EXPOSE 8000

ENV PYTHONUNBUFFERED=1

CMD ["sh", "-c", "alembic upgrade head && uvicorn src.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
