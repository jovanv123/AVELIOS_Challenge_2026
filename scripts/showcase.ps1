# Launch VIP in showcase mode on Windows (see scripts/showcase.sh): the normal app plus the
# "Under the hood" panel. For demos and pitches only: it shows case facts in the browser.
#   run showcase                  (from the repo root, via run.cmd)
#   powershell -ExecutionPolicy Bypass -File scripts\showcase.ps1 [-Port 8010]
param([int]$Port = 0)
. (Join-Path $PSScriptRoot 'common.ps1')
$Port = Get-VipPort $Port
Assert-VipEnvFile
Assert-VipPortFree $Port 'run showcase'
$url = "http://127.0.0.1:$Port"
Write-Host "VIP showcase -> $url"
Start-VipWhenReady "$url/api/health" { param($u) Start-Process $u } @($url)
Start-VipServer '127.0.0.1' $Port "http://127.0.0.1:$Port,http://localhost:$Port" $true
