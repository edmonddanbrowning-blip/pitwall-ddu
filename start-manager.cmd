@echo off
setlocal
cd /d "%~dp0"
if not exist "RaceDisplay.html" (
  echo RaceDisplay.html is missing. Build the simulator or use the Desktop release.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Create .venv and install bridge\requirements.txt first. See the desktop guide.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -B -X utf8 "bridge\manager.py" %*
if errorlevel 1 (
  pause
  exit /b 1
)
