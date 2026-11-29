# Shared helpers for the Windows launch scripts (game.ps1, showcase.ps1, android.ps1).
# Dot-sourced by them; works in Windows PowerShell 5.1 and PowerShell 7.

$ErrorActionPreference = 'Continue'  # 'Stop' would turn uvicorn's and openssl's stderr output into errors on PowerShell 5.1
Set-Location (Join-Path $PSScriptRoot '..')  # launch/ lives in the repo root

function Get-VipPort([int]$Port) {
  if ($Port -gt 0) { return $Port }
  if ($env:PORT) { return [int]$env:PORT }
  return 8000
}

function Get-VipPython {
  foreach ($candidate in @('.venv\Scripts\python.exe', (Join-Path $env:LOCALAPPDATA 'venvs\samuraji2026-py312\Scripts\python.exe'))) {
    if (Test-Path $candidate) { return $candidate }
  }
  Write-Host 'No Python environment found. Create one first (see README "Run locally"):' -ForegroundColor Red
  Write-Host '  py -3.12 -m venv .venv' -ForegroundColor Red
  Write-Host '  .venv\Scripts\python.exe -m pip install -r requirements.txt' -ForegroundColor Red
  exit 1
}

function Assert-VipEnvFile {
  if (-not (Test-Path '.env')) {
    Write-Host 'No .env found. Copy .env.example to .env and add OPENAI_API_KEY.' -ForegroundColor Red
    exit 1
  }
}

function Assert-VipPortFree([int]$Port, [string]$Command) {
  $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
  if ($busy) {
    Write-Host "Port $Port is already in use. Stop that server first, or run: $Command -Port 8010" -ForegroundColor Red
    exit 1
  }
}

# Open a URL (or run an action) once the server answers its health check, without blocking the server.
function Start-VipWhenReady([string]$HealthUrl, [scriptblock]$OnReady, [object[]]$Arguments) {
  Start-Job -ScriptBlock {
    param($health, $action, $actionArgs)
    # certificate checks off for the self-signed --wifi certificate (this job only)
    try { [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true } } catch { }
    for ($i = 0; $i -lt 60; $i++) {
      try {
        Invoke-WebRequest $health -UseBasicParsing -TimeoutSec 1 | Out-Null
        & ([scriptblock]::Create($action)) @actionArgs
        break
      } catch { Start-Sleep -Milliseconds 250 }
    }
  } -ArgumentList $HealthUrl, $OnReady.ToString(), $Arguments | Out-Null
}

# Start uvicorn in the foreground (Ctrl+C stops it).
function Start-VipServer([string]$BindHost, [int]$Port, [string]$Origins, [bool]$Showcase, [string[]]$ExtraArgs = @()) {
  $py = Get-VipPython
  Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
  if ($Showcase) { $env:VIP_SHOWCASE = '1' } else { Remove-Item Env:VIP_SHOWCASE -ErrorAction SilentlyContinue }
  $env:APP_ALLOWED_ORIGINS = $Origins
  Write-Host '(Ctrl+C to stop)'
  & $py -m uvicorn vip.api.main:app --app-dir src --host $BindHost --port $Port --env-file .env @ExtraArgs
}
