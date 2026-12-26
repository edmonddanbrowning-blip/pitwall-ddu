@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3 -m venv .venv
  )
)
if not exist ".venv\Scripts\python.exe" goto fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "bridge\requirements.txt"
if errorlevel 1 goto fail
echo Setup complete. Run start-manager.cmd.
exit /b 0
:fail
echo Setup failed. Check your Python 3.12 installation and internet access.
pause
exit /b 1
