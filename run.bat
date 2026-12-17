@echo off
rem Runs Pulsar in your browser (no app window). For the real app, use build.bat or run-app.bat.
cd /d "%~dp0"
rem Pulsar needs Python 3.11 to 3.14 (a brand-new Python lacks some packages for a while).
set "PY="
for %%V in (3.13 3.12 3.11 3.14) do if not defined PY py -%%V -c "" >nul 2>nul && set "PY=py -%%V"
if not defined PY set "PY=python"

if not exist ".venv\Scripts\python.exe" (
  echo Setting up Pulsar for the first time...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Couldn't create a Python environment. Install Python 3.13 first.
    pause
    exit /b 1
  )
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements-desktop.txt
  rem Optional: Whisper lyrics. If it can't install on this Python, Pulsar works without it.
  ".venv\Scripts\python.exe" -m pip install -q -r requirements-whisper.txt >nul 2>nul
)

if not exist "pulsar.toml" copy pulsar.example.toml pulsar.toml >nul

".venv\Scripts\python.exe" -m pulsar --open %*
pause
