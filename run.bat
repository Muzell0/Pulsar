@echo off
rem Runs Pulsar in your browser (no app window). For the real app, use build.bat or run-app.bat.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Setting up Pulsar for the first time...
  py -3.11 -m venv .venv 2>nul || python -m venv .venv
  if errorlevel 1 (
    echo Couldn't create a Python environment. Install Python 3.11 or newer first.
    pause
    exit /b 1
  )
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements-desktop.txt
)

if not exist "pulsar.toml" copy pulsar.example.toml pulsar.toml >nul

".venv\Scripts\python.exe" -m pulsar --open %*
pause
