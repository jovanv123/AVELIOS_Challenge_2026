# See VIP the way it runs on Android, on Windows (see launch/android.sh).
#   launch\run android               phone preview in your browser (or, with a phone on USB and adb
#                             installed, straight on that phone)
#   launch\run android -Wifi         real phone on the same Wi-Fi, over HTTPS (needs openssl, e.g. from Git for Windows)
#   launch\run android -Showcase     any of the above with the "Under the hood" panel
param([int]$Port = 0, [switch]$Wifi, [switch]$Showcase)
. (Join-Path $PSScriptRoot 'common.ps1')
$Port = Get-VipPort $Port
Assert-VipEnvFile
Assert-VipPortFree $Port 'launch\run android'

$bindHost = '127.0.0.1'
$origins = "http://127.0.0.1:$Port,http://localhost:$Port"
$extra = @()
$health = "http://127.0.0.1:$Port/api/health"

if ($Wifi) {
  # This computer's address on the network that has the default route.
  $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1
  $lanIp = if ($route) { (Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 | Select-Object -First 1).IPAddress }
  if (-not $lanIp) { Write-Host "Couldn't find this computer's Wi-Fi address." -ForegroundColor Red; exit 1 }
  $openssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
  if (-not $openssl) { $openssl = Join-Path $env:ProgramFiles 'Git\usr\bin\openssl.exe' }
  if (-not (Test-Path $openssl)) {
    Write-Host 'Wi-Fi mode needs openssl to make an HTTPS certificate. Install Git for Windows (it includes openssl) and try again.' -ForegroundColor Red
    exit 1
  }
  New-Item -ItemType Directory -Force -Path '.certs' | Out-Null
  & $openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj '/CN=VIP dev' `
    -addext "subjectAltName=IP:$lanIp,IP:127.0.0.1,DNS:localhost" `
    -keyout '.certs\vip-dev-key.pem' -out '.certs\vip-dev.pem' 2>$null
  $bindHost = '0.0.0.0'
  $origins = "https://${lanIp}:$Port,https://127.0.0.1:$Port,https://localhost:$Port"
  $extra = @('--ssl-keyfile', '.certs\vip-dev-key.pem', '--ssl-certfile', '.certs\vip-dev.pem')
  $health = "https://127.0.0.1:$Port/api/health"
  Write-Host "On the phone (same Wi-Fi), open:  https://${lanIp}:$Port"
  Write-Host '  Chrome warns about the self-signed certificate: Advanced -> Proceed.'
  Write-Host '  WARNING: anyone on this network can reach this server, which spends your API key.' -ForegroundColor Yellow
  Write-Host '  Use it on a trusted network only, and stop it (Ctrl+C) when you are done.' -ForegroundColor Yellow
  Start-VipWhenReady $health { } @()
}
elseif ((Get-Command adb -ErrorAction SilentlyContinue) -and ((adb devices | Select-String "`tdevice$") -ne $null)) {
  # Phone on USB: its localhost:PORT goes to this computer, so the microphone works without HTTPS.
  adb reverse "tcp:$Port" "tcp:$Port" | Out-Null
  Write-Host 'Opening VIP on the phone connected over USB.'
  Start-VipWhenReady $health { param($p) adb shell am start -a android.intent.action.VIEW -d "http://localhost:$p" | Out-Null } @($Port)
}
else {
  $url = "http://127.0.0.1:$Port/static/phone-preview.html"
  Write-Host "No Android phone on USB (adb), so opening the phone preview in your browser: $url"
  Write-Host '  For a real phone: connect it with USB debugging on, or run: launch\run android -Wifi'
  Start-VipWhenReady $health { param($u) Start-Process $u } @($url)
}

Start-VipServer $bindHost $Port $origins ([bool]$Showcase) $extra
