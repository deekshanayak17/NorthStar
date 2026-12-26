@echo off
title NorthStar
cd /d "%~dp0"
set "PY=py -3"
py -3 --version >nul 2>&1 || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if errorlevel 1 (
  echo NorthStar needs Python 3.11 or newer. Get it from https://www.python.org/downloads/
  pause
  exit /b 1
)
if not exist ".venv\ready" (
  echo Setting up NorthStar for the first time. This can take a minute...
  %PY% -m venv .venv || goto failed
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto failed
  echo ok> ".venv\ready"
)
if not defined PORT set PORT=5050
set OPEN_BROWSER=1
echo Keep this window open while you use NorthStar. Close it to stop.
".venv\Scripts\python.exe" run.py
:failed
echo.
echo NorthStar stopped. If you did not close it yourself, the reason is above.
pause
