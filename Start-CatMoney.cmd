@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Complete the first-time setup in README.md before starting CatMoney.
    pause
    exit /b 1
)
echo Keep this window open while using the dashboard. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -X utf8 backend\main.py
if errorlevel 1 pause
