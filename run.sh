#!/usr/bin/env bash
set -euo pipefail

if [ ! -d ".venv" ]; then
  echo "Creating Python virtual environment..."
  python3 -m venv .venv
fi

echo "Installing dependencies..."
.venv/bin/pip install -q -r requirements.txt

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Created .env from .env.example — add your LLM API key before launching live jobs!"
fi

echo "Generating synthetic Project Alpha dataset..."
.venv/bin/python scripts/generate_data.py

echo "Starting Amber Computer Dashboard & API at http://localhost:8000 ..."
exec .venv/bin/uvicorn src.api.app:app --host 0.0.0.0 --port 8000
