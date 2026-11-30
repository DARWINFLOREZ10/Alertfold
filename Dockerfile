FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir .

FROM python:3.12-slim
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ALERTFOLD_DB=/app/data/alertfold.db
RUN useradd --system --uid 10001 --home-dir /app alertfold \
    && mkdir -p /app/data \
    && chown alertfold:alertfold /app/data
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
USER alertfold
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health/ready', timeout=2)"
CMD ["sh", "-c", "exec alertfold serve --host 0.0.0.0 --port \"${PORT:-8000}\""]
