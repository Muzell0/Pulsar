# Builds dist\Pulsar-Setup.exe: Pulsar.exe with PyInstaller (dist\Pulsar), then the setup with Inno Setup 6.
# Run: powershell -ExecutionPolicy Bypass -File installer\build.ps1
# It uses its own Python environment (.build-venv, Python 3.11 to 3.14), so nothing else on the PC changes.
# GitHub Actions runs it with -Ci, which uses the Python on PATH instead.
param([switch]$Ci)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path $here
Set-Location $root

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 isn't installed. Get it with: winget install JRSoftware.InnoSetup" }

# Signs a file with Azure Artifact Signing, when the workflow turned it on (PULSAR_SIGN). Otherwise does nothing.
function Sign($file) {
  if (-not $env:PULSAR_SIGN) { return }
  $home_ = Join-Path $root ".signing"
  $dlib = Join-Path $home_ "bin\x64\Azure.CodeSigning.Dlib.dll"
  if (-not (Test-Path $dlib)) {
    New-Item -ItemType Directory -Force $home_ | Out-Null
    $zip = Join-Path $home_ "client.zip"
    Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.artifactsigning.client/1.0.151/microsoft.artifactsigning.client.1.0.151.nupkg" -OutFile $zip
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne "35375A4BC4E1102DA729FC3D8D9925F774C3BAAE6B8B7FF6398D948CA9AB0D8A") { throw "Microsoft's signing client isn't the file it should be" }
    Expand-Archive $zip $home_ -Force
    @{ Endpoint = $env:SIGN_ENDPOINT; CodeSigningAccountName = $env:SIGN_ACCOUNT; CertificateProfileName = $env:SIGN_PROFILE } |
      ConvertTo-Json | Set-Content (Join-Path $home_ "metadata.json") -Encoding utf8NoBOM
  }
  $tool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\10.*\x64\signtool.exe" | Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1
  if (-not $tool) { throw "SignTool isn't here (Windows SDK)" }
  & $tool.FullName sign /v /fd SHA256 /tr "http://timestamp.acs.microsoft.com" /td SHA256 /dlib $dlib /dmdf (Join-Path $home_ "metadata.json") $file; Check "Signing $file"
  & $tool.FullName verify /pa $file; Check "Checking the signature on $file"
}

function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed ($LASTEXITCODE)" } }

if ($Ci) {
  $py = "python"
} else {
  $py = Join-Path $root ".build-venv\Scripts\python.exe"
  if (-not (Test-Path $py)) {
    foreach ($v in "3.13", "3.12", "3.11", "3.14") {
      cmd /c "py -$v -m venv .build-venv >nul 2>nul"
      if (Test-Path $py) { break }
    }
    if (-not (Test-Path $py)) { throw "Pulsar builds with Python 3.11 to 3.14. Install Python 3.13 from python.org." }
  }
}

"Installing build packages..."
& $py -m pip install --quiet --disable-pip-version-check --upgrade pip; Check "Updating pip"
& $py -m pip install --quiet --disable-pip-version-check -r requirements-desktop.txt pyinstaller; Check "Installing packages"
# Whisper lyrics are optional: if they can't install on this Python, Pulsar is built without them.
cmd /c "`"$py`" -m pip install --quiet --disable-pip-version-check -r requirements-whisper.txt >nul 2>nul"
if ($LASTEXITCODE -ne 0) { "Whisper lyrics didn't install; building without them." }

"Building Pulsar.exe..."
& $py installer\make_history.py; Check "Version history"
& $py -m PyInstaller pulsar.spec --noconfirm --clean --log-level WARN; Check "PyInstaller"

Sign "dist\Pulsar\Pulsar.exe"

$ver = (& $py -c "import pulsar; print(pulsar.__version__)").Trim()
"Building Pulsar-Setup.exe ($ver)..."
& $iscc "/Qp" "/DAppVer=$ver" (Join-Path $here "pulsar.iss"); Check "Inno Setup"

Sign "dist\Pulsar-Setup.exe"  # before latest.json, which holds its fingerprint

# latest.json: what Pulsar's updater reads from the "Latest build" release (version, fingerprint, notes).
& $py installer\make_history.py --latest dist\Pulsar-Setup.exe; Check "latest.json"
Get-Item dist\Pulsar-Setup.exe, dist\latest.json | Select-Object Name, Length, LastWriteTime
