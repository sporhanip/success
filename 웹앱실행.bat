@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [!] Run setup.bat first.
  pause
  exit /b
)
set PYTHONWARNINGS=ignore
set PYTHONIOENCODING=utf-8
echo Starting video editor web app... (closing this window stops it)
".venv\Scripts\python.exe" app.py
echo.
echo The web app has stopped. If you see an error above, send it to Claude.
pause
