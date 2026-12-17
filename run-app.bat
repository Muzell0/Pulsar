@echo off
rem Runs the desktop app straight from the source code (no build step). Good for trying changes.
cd /d "%~dp0"
rem Pulsar needs Python 3.11 to 3.14 (a brand-new Python lacks some packages for a while).
set "PY="
for %%V in (3.13 3.12 3.11 3.14) do if not defined PY py -%%V -c "" >nul 2>nul && set "PY=py -%%V"
if not defined PY set "PY=python"
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
)
".venv\Scripts\python.exe" -m pip install -q -r requirements-desktop.txt
rem Optional: Whisper lyrics. If it can't install on this Python, Pulsar works without it.
".venv\Scripts\python.exe" -m pip install -q -r requirements-whisper.txt >nul 2>nul
start "" ".venv\Scripts\pythonw.exe" -m pulsar.desktop
