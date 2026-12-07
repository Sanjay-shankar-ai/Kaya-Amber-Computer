# One-command setup & launch for Windows PowerShell
$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
}

Write-Host "Installing dependencies..."
.\.venv\Scripts\pip.exe install -q -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example — remember to add your LLM API key!" -ForegroundColor Yellow
}

Write-Host "Generating synthetic Project Alpha dataset..."
.\.venv\Scripts\python.exe scripts\generate_data.py

Write-Host "Starting Amber Computer Dashboard & API at http://localhost:8000 ..." -ForegroundColor Green
.\.venv\Scripts\uvicorn.exe src.api.app:app --host 0.0.0.0 --port 8000
