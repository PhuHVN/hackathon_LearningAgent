# Chạy API từ root repo LearingAgent — PYTHONPATH trỏ tới ai\src (package learing_agent)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONPATH = Join-Path $PSScriptRoot "ai\src"
Write-Host "PYTHONPATH=$env:PYTHONPATH"
Write-Host "Starting uvicorn..."
python -m uvicorn learing_agent.main:app --reload --host 127.0.0.1 --port 8000
