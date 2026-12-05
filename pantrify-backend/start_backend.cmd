@echo off
cd /d "%~dp0"
echo Starting Pantrify FastAPI on port 8000...
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
