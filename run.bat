@echo off
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag and drop a video file onto run.bat.
  pause
  exit /b
)
if not exist ".venv\Scripts\python.exe" (
  echo [!] Run setup.bat first.
  pause
  exit /b
)
set PYTHONWARNINGS=ignore
set PYTHONIOENCODING=utf-8
for %%F in (%*) do (
  echo.
  echo ===== %%~nxF =====
  ".venv\Scripts\python.exe" main.py "%%~fF"
)
echo.
echo Done. Results are in the result folder.
pause
