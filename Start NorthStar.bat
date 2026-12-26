@echo off
rem Starts NorthStar with the Python already on this computer.
set "PYDIR=%APPDATA%\uv\python\cpython-3.13.5-windows-x86_64-none"
if exist "%PYDIR%\python.exe" set "PATH=%PYDIR%;%PATH%"
call "%~dp0start.bat"
