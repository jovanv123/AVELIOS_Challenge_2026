# Launch VIP as the normal game on Windows (see launch/game.sh).
#   launch\run game                      (from the repo root, via launch\run.cmd)
#   powershell -ExecutionPolicy Bypass -File launch\game.ps1 [-Port 8010]
param([int]$Port = 0)
. (Join-Path $PSScriptRoot 'common.ps1')
$Port = Get-VipPort $Port
Assert-VipEnvFile
Assert-VipPortFree $Port 'launch\run game'
$url = "http://127.0.0.1:$Port"
Write-Host "VIP -> $url"
Start-VipWhenReady "$url/api/health" { param($u) Start-Process $u } @($url)
Start-VipServer '127.0.0.1' $Port "http://127.0.0.1:$Port,http://localhost:$Port" $false
