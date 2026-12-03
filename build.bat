@echo off
rem Builds Pulsar.exe (a real Windows app) into dist\Pulsar\. Takes a few minutes the first time.
cd /d "%~dp0"

if not exist ".build-venv\Scripts\python.exe" (
  echo Setting up the build environment...
  py -3.11 -m venv .build-venv 2>nul || python -m venv .build-venv
  if errorlevel 1 ( echo Install Python 3.11 or newer first: winget install Python.Python.3.11 & pause & exit /b 1 )
)
".build-venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".build-venv\Scripts\python.exe" -m pip install -r requirements-desktop.txt pyinstaller
if errorlevel 1 ( echo Installing packages failed. & pause & exit /b 1 )

echo Building Pulsar.exe...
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
