# Chạy API từ thư mục ai/ (để import learing_agent và đọc .env)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONPATH = Join-Path $PSScriptRoot "src"
Write-Host "PYTHONPATH=$env:PYTHONPATH"
Write-Host "Starting uvicorn learing_agent.main:app ..."
python -m uvicorn learing_agent.main:app --reload --host 127.0.0.1 --port 8000
