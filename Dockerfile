FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    AMBER_PDF_BROWSER_PATH=/usr/bin/chromium

# System dependencies for Chromium headless A4 PDF rendering, Matplotlib, and healthchecks
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    curl \
    fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml .env.example ./
COPY manifests ./manifests
COPY scripts ./scripts
COPY src ./src

# Pre-generate synthetic Project Alpha dataset into /app/data
RUN mkdir -p /app/data /app/logs && python -m scripts.generate_data

EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8100/health >/dev/null || exit 1

CMD ["python", "-m", "src.mcp_gateway", "--transport", "http", "--host", "0.0.0.0", "--port", "8100"]
