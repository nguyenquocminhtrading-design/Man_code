$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$NodeDir = "$env:LOCALAPPDATA\Programs\nodejs"
if (Test-Path $NodeDir) {
    $env:Path = "$NodeDir;" + $env:Path
}

Write-Host "Starting DOF Export Audit Backend (port 8000)..." -ForegroundColor Cyan
Start-Process -NoNewWindow -FilePath "python" -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" -WorkingDirectory "$Root\backend"

Write-Host "Starting DOF Export Audit Frontend (port 5173)..." -ForegroundColor Cyan
Set-Location "$Root\frontend"
& "$NodeDir\npm.cmd" run dev
