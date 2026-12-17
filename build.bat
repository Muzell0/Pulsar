@echo off
rem Builds Pulsar.exe (a real Windows app) into dist\Pulsar\. Takes a few minutes the first time.
cd /d "%~dp0"
rem Pulsar needs Python 3.11 to 3.14 (a brand-new Python lacks some packages for a while).
set "PY="
for %%V in (3.13 3.12 3.11 3.14) do if not defined PY py -%%V -c "" >nul 2>nul && set "PY=py -%%V"
if not defined PY set "PY=python"

if not exist ".build-venv\Scripts\python.exe" (
  echo Setting up the build environment...
  %PY% -m venv .build-venv
  if errorlevel 1 ( echo Install Python 3.13 first: winget install Python.Python.3.11 & pause & exit /b 1 )
)
".build-venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".build-venv\Scripts\python.exe" -m pip install -r requirements-desktop.txt pyinstaller
if errorlevel 1 ( echo Installing packages failed. & pause & exit /b 1 )
rem Optional: Whisper lyrics. If it can't install on this Python, Pulsar works without it.
".build-venv\Scripts\python.exe" -m pip install -q -r requirements-whisper.txt >nul 2>nul

echo Building Pulsar.exe...
".build-venv\Scripts\python.exe" installer\make_history.py >nul 2>nul
".build-venv\Scripts\python.exe" -m PyInstaller pulsar.spec --noconfirm --clean
if errorlevel 1 ( echo The build failed. Scroll up for the error. & pause & exit /b 1 )

rem Start menu + desktop shortcuts
powershell -NoProfile -Command ^
  "$exe = (Resolve-Path 'dist\Pulsar\Pulsar.exe').Path; $ws = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {" ^
  "  $s = $ws.CreateShortcut((Join-Path $dir 'Pulsar.lnk')); $s.TargetPath = $exe; $s.WorkingDirectory = (Split-Path $exe); $s.IconLocation = $exe; $s.Save() }"

echo.
echo  Done. Pulsar is in dist\Pulsar\ and on your Start menu and desktop.
echo  Your settings and downloads live in %%APPDATA%%\Pulsar, so rebuilding never touches them.
echo.
pause
