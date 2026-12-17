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
rem  Pulsar needs Python 3.11 to 3.14. A brand-new Python (3.15 and up) is skipped
rem  on purpose: some of the packages Pulsar uses don't support it for a few months.
set "PY="
for %%V in (3.13 3.12 3.11 3.14) do (
  if not defined PY py -%%V -c "" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY python -c "import sys; assert (3, 11) <= sys.version_info[:2] <= (3, 14)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo  Installing Python 3.13 for Pulsar ^(your other Pythons stay as they are^)...
  winget install --id Python.Python.3.13 -e --silent --accept-package-agreements --accept-source-agreements
  set "PY=py -3.13"
  py -3.13 -c "" >nul 2>nul || ( echo  Python didn't install. Restart your PC and run this again. & pause & exit /b 1 )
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
rem  An environment made with a Python Pulsar can't use (say, 3.15 from an earlier try) is rebuilt.
if exist "%APP%\.venv\Scripts\python.exe" (
  "%APP%\.venv\Scripts\python.exe" -c "import sys; assert (3, 11) <= sys.version_info[:2] <= (3, 14)" >nul 2>nul || (
    echo  Rebuilding Pulsar's Python environment with a supported Python...
    rmdir /s /q "%APP%\.venv"
  )
)
if not exist "%APP%\.venv\Scripts\pythonw.exe" (
  echo  Setting up Pulsar's Python environment...
  %PY% -m venv "%APP%\.venv" || ( echo  Couldn't create the environment. & pause & exit /b 1 )
)
"%APP%\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
echo  Installing what Pulsar needs (a few minutes the first time)...
"%APP%\.venv\Scripts\python.exe" -m pip install -r "%APP%\requirements-desktop.txt" --quiet
if errorlevel 1 ( echo  Installing packages failed. Scroll up for the error. & pause & exit /b 1 )
rem  Whisper lyrics are optional: if they can't install, Pulsar still works without them.
echo  Installing Whisper lyrics (optional)...
"%APP%\.venv\Scripts\python.exe" -m pip install -r "%APP%\requirements-whisper.txt" --quiet >nul 2>nul
if errorlevel 1 echo  Whisper lyrics couldn't install on this PC, so that one feature is off. Everything else works.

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
