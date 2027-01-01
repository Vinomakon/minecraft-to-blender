@echo off
rem Double-click to start Chunkport. The first start downloads what the window needs.
setlocal
cd /d "%~dp0"
set "OWN=%LOCALAPPDATA%\Chunkport"
rem The name up to version 0.7.2. Whoever has that folder keeps it.
if not exist "%OWN%\" if exist "%LOCALAPPDATA%\MC to Blender\" set "OWN=%LOCALAPPDATA%\MC to Blender"
set "ENVDIR=%OWN%\python"
"%ENVDIR%\Scripts\python.exe" -c "import numpy, PySide6.QtWidgets" >nul 2>&1
if not errorlevel 1 goto start

echo First start: setting things up. This takes a minute or two...
set "PYTHON="
call :try py
if not defined PYTHON call :try python
rem Blender brings its own Python.
if not defined PYTHON for /d %%B in ("%ProgramFiles%\Blender Foundation\Blender *") do for /d %%V in ("%%B\*") do if not defined PYTHON call :try "%%V\python\bin\python.exe"
if not defined PYTHON (
    echo Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ and try again.
    pause
    exit /b 1
)
%PYTHON% -m venv --clear "%ENVDIR%"
if errorlevel 1 goto failed
"%ENVDIR%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r chunkport\app\requirements.txt
if errorlevel 1 goto failed

:start
start "" "%ENVDIR%\Scripts\pythonw.exe" chunkport\app\main.py
exit /b 0

:failed
echo The setup did not work. Check your internet connection and try again. The lines above say what went wrong.
pause
exit /b 1

:try
%1 -c "import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 set PYTHON=%1
exit /b 0
