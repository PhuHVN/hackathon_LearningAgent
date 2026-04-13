@echo off
cd /d "%~dp0"
set PYTHONPATH=%~dp0ai\src
echo PYTHONPATH=%PYTHONPATH%
python -m uvicorn learing_agent.main:app --reload --host 127.0.0.1 --port 8000
