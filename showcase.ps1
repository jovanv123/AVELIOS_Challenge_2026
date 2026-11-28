# Launch VIP in showcase mode on Windows (see showcase.sh). Run: powershell -ExecutionPolicy Bypass -File showcase.ps1
param([int]$Port = 8000)
Set-Location $PSScriptRoot
$py = Join-Path $env:LOCALAPPDATA 'venvs\samuraji2026-py312\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = '.venv\Scripts\python.exe' }
if (-not (Test-Path $py)) { Write-Error 'No Python environment found; see README "Run locally".'; exit 1 }
if (-not (Test-Path '.env')) { Write-Error 'No .env found. Copy .env.example to .env and add OPENAI_API_KEY.'; exit 1 }
$url = "http://127.0.0.1:$Port"
Write-Host "VIP showcase -> $url  (Ctrl+C to stop)"
Start-Job -ScriptBlock {
  param($u)
  for ($i = 0; $i -lt 40; $i++) {
    try { Invoke-WebRequest "$u/api/health" -UseBasicParsing -TimeoutSec 1 | Out-Null; Start-Process $u; break } catch { Start-Sleep -Milliseconds 250 }
  }
} -ArgumentList $url | Out-Null
$env:VIP_SHOWCASE = '1'
$env:APP_ALLOWED_ORIGINS = "http://127.0.0.1:$Port,http://localhost:$Port"
& $py -m uvicorn vip.backend.app.main:app --host 127.0.0.1 --port $Port --env-file .env
