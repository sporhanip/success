@echo off
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
if not exist ".venv\Scripts\python.exe" "%PY%" -m venv .venv
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install --timeout 60 --retries 10 -r requirements.txt
if not exist ".env" copy ".env.example" ".env" >nul
echo.
echo Setup complete. Put your ANTHROPIC_API_KEY in the .env file.
pause
