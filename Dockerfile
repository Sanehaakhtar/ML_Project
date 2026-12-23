# Serves the API and the built web app over the pipeline outputs. CPU only.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 libexpat1 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# Few parallel downloads and a long timeout, so the build also finishes on a slow connection.
ENV UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv UV_HTTP_TIMEOUT=600 UV_CONCURRENT_DOWNLOADS=3 \
    PYTHONUTF8=1 PATH=/opt/venv/bin:$PATH
COPY pyproject.toml uv.lock ./
# The cache mount keeps finished downloads if a build is interrupted.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project \
 && uv pip install --python /opt/venv pytest==9.2.0
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --inexact
EXPOSE 8000
CMD ["uvicorn", "aabflow.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
