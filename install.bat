@echo off
setlocal EnableExtensions
rem ===================================================================
rem  Pulsar installer. Run it once. After that, Pulsar updates itself
rem  from GitHub (Settings > Updates), so you never copy files again.
rem ===================================================================
set "REPO=https://github.com/Muzell0/Pulsar.git"

echo.
echo  Installing Pulsar...
echo.

rem --- git ---------------------------------------------------------------
where git >nul 2>nul
if errorlevel 1 (
  echo  Git isn't installed. Installing it now...
  winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements
  set "PATH=%PATH%;%ProgramFiles%\Git\cmd"
  where git >nul 2>nul || ( echo  Git didn't install. Get it from https://git-scm.com and run this again. & pause & exit /b 1 )
)

rem --- python -------------------------------------------------------------
set "PY="
py -3.11 -c "" >nul 2>nul && set "PY=py -3.11"
if not defined PY py -3 -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo  Python 3.11 or newer isn't installed. Installing it now...
  winget install --id Python.Python.3.11 -e --silent --accept-package-agreements --accept-source-agreements
  set "PY=py -3.11"
  py -3.11 -c "" >nul 2>nul || ( echo  Python didn't install. Restart your PC and run this again. & pause & exit /b 1 )
)

rem --- get the code (always a fresh clone in your user folder, so updates can pull)
set "APP=%LOCALAPPDATA%\Pulsar\app"

if exist "%APP%\.git" (
  echo  Pulsar is already here, getting the newest version...
  git -C "%APP%" pull --ff-only
) else (
  echo  Downloading Pulsar from GitHub. If a GitHub sign-in window pops up, sign in.
  git clone "%REPO%" "%APP%"
  if errorlevel 1 ( echo  Couldn't download Pulsar. Check that %REPO% exists and you can open it. & pause & exit /b 1 )
)

rem --- python environment -----------------------------------------------
if not exist "%APP%\.venv\Scripts\pythonw.exe" (
  echo  Setting up Pulsar's Python environment...
  %PY% -m venv "%APP%\.venv" || ( echo  Couldn't create the environment. & pause & exit /b 1 )
)
"%APP%\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
echo  Installing what Pulsar needs (a few minutes the first time)...
"%APP%\.venv\Scripts\python.exe" -m pip install -r "%APP%\requirements-desktop.txt" --quiet
if errorlevel 1 ( echo  Installing packages failed. Scroll up for the error. & pause & exit /b 1 )

rem --- Start menu and desktop shortcuts -------------------------------
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$app = '%APP%'; $ws = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {" ^
  "  $s = $ws.CreateShortcut((Join-Path $dir 'Pulsar.lnk'));" ^
  "  $s.TargetPath = (Join-Path $app '.venv\Scripts\pythonw.exe'); $s.Arguments = '-m pulsar.desktop';" ^
  "  $s.WorkingDirectory = $app; $s.IconLocation = (Join-Path $app 'pulsar\web\icons\pulsar.ico'); $s.Description = 'Pulsar music player'; $s.Save() }"

echo.
echo  Done! Pulsar is on your Start menu and desktop.
echo  Updates: open Pulsar, go to Settings, and hit Update when one shows up.
echo.
start "" /D "%APP%" "%APP%\.venv\Scripts\pythonw.exe" -m pulsar.desktop
timeout /t 4 >nul
