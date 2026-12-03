@echo off
rem Pulsar launcher for Windows. First run sets everything up, later runs just start it.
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
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

if not exist "pulsar.toml" copy pulsar.example.toml pulsar.toml >nul

where deno >nul 2>nul || where node >nul 2>nul || (
  echo.
  echo  YouTube playback needs Deno. Install it once with:  winget install DenoLand.Deno
  echo  Local files work without it.
  echo.
)

".venv\Scripts\python.exe" -m pulsar --open %*
pause
