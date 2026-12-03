@echo off
rem Runs the desktop app straight from the source code (no build step). Good for trying changes.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv 2>nul || python -m venv .venv
)
".venv\Scripts\python.exe" -m pip install -q -r requirements-desktop.txt
start "" ".venv\Scripts\pythonw.exe" -m pulsar.desktop
