# Starts the built Pulsar.exe for real, with a data folder of its own: it answers, opening it twice brings the first one
# forward, Restart Pulsar opens a new one, and it quits completely. Run after installer\build.ps1:
#   pwsh tests\smoke_exe.ps1 [-Exe dist\Pulsar\Pulsar.exe]
param([string]$Exe = (Join-Path $PSScriptRoot "..\dist\Pulsar\Pulsar.exe"), [int]$Port = 8791)
$ErrorActionPreference = "Stop"
$Exe = (Resolve-Path $Exe).Path
$dir = Join-Path ([IO.Path]::GetTempPath()) "pulsar-smoke-$PID"
New-Item -ItemType Directory -Force $dir | Out-Null
$env:PULSAR_CONFIG = Join-Path $dir "pulsar.toml"
[IO.File]::WriteAllText($env:PULSAR_CONFIG, "port = $Port`ndata_dir = '$dir\data'`nmusic_dirs = ['$dir']`n")
$url = "http://127.0.0.1:$Port"

function Ask($path) { Invoke-RestMethod "$url$path" -TimeoutSec 5 -NoProxy }
function Running { @(Get-Process Pulsar -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $Exe }) }
function Wait-For($what, $seconds, [scriptblock]$check) {
  $end = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $end) {
    try { if (& $check) { Write-Host "ok: $what"; return } } catch { }
    Start-Sleep -Milliseconds 500
  }
  throw "Didn't happen in $seconds seconds: $what"
}

try {
  $first = Start-Process $Exe -PassThru
  Wait-For "Pulsar answers" 90 { (Ask "/api/info").name -eq "Pulsar" }
  Wait-For "its window is there" 30 { (Ask "/api/pc").app }
  try { Wait-For "its page opened in the window" 60 { @((Ask "/api/player").clients).Count -gt 0 } }
  catch { Write-Host "::warning::The page didn't open in the window. Is the WebView2 runtime on this machine?" }

  $second = Start-Process $Exe -PassThru
  if (-not $second.WaitForExit(30000)) { throw "Opening it twice runs it twice" }
  if ($first.HasExited) { throw "Opening it twice closed the first one" }
  Write-Host "ok: opening it twice brings the first one forward"

  Invoke-RestMethod "$url/api/restart" -Method Post -ContentType "application/json" -Body "{}" -TimeoutSec 10 -NoProxy | Out-Null
  if (-not $first.WaitForExit(25000)) { throw "Restart Pulsar didn't close the old one" }
  Wait-For "Restart Pulsar opened a new one" 90 { (Ask "/api/pc").app -and (Running).Count -eq 1 }

  Start-Process $Exe -ArgumentList "--quit" -Wait
  Wait-For "it quits completely" 20 { (Running).Count -eq 0 }
  if (Test-Path "$dir\data\debug\running*.json") { throw "It didn't close the normal way, so the next start would say it crashed" }
  Write-Host "ok: it closed the normal way"
} catch {
  Write-Host "::error::$_"
  Get-Content "$dir\data\pulsar.log" -Tail 60 -ErrorAction SilentlyContinue | Write-Host
  exit 1
} finally {
  Running | Stop-Process -Force -ErrorAction SilentlyContinue
  Start-Sleep 1
  Remove-Item $dir -Recurse -Force -ErrorAction SilentlyContinue
}
