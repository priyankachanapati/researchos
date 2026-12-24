# ResearchOS backend: one image for the API (web service) and the agent worker.
#   API:    uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT
#   Worker: python -m app.worker
# Secrets are never baked in: every key comes from the host's environment at runtime.
FROM python:3.12-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    MODEL_CACHE_DIR=/app/models \
    KB_CACHE_DIR=/app/.kb-cache/repos

# WeasyPrint (PDF export) needs Pango/HarfBuzz/fontconfig and a few fonts.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libfontconfig1 fonts-dejavu-core fonts-liberation \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app

# Dependencies first (cached layer), then the code.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
RUN uv sync --frozen --no-dev

# Bake the embedding and reranking models into the image (no download on first request).
RUN uv run --no-sync python -c "from app.rag.models import default_embedder, default_reranker; \
from app.core.config import Settings; import os; \
default_embedder(os.environ['MODEL_CACHE_DIR']).embed_query('warm up'); \
default_reranker(os.environ['MODEL_CACHE_DIR'], Settings.model_fields['kb_rerank_model'].default)"

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app
# fontconfig (WeasyPrint) needs a writable cache directory for the non-root user
ENV PATH="/app/.venv/bin:$PATH" HOME=/home/app XDG_CACHE_HOME=/tmp/.cache
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
