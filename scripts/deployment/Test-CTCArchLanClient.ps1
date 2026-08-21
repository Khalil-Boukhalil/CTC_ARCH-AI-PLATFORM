[CmdletBinding()]
param(
    [string]$Hostname = "ai.ctc-arch.lan"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

Write-Output "DNS resolution:"
Resolve-DnsName $Hostname -Type A

Write-Output "Expected reachable ports:"
foreach ($port in @(80, 443)) {
    $result = Test-NetConnection $Hostname -Port $port -InformationLevel Quiet
    Write-Output "TCP $port = $result"
    if (-not $result) { throw "Required TCP port $port is not reachable." }
}

Write-Output "Expected blocked internal ports:"
foreach ($port in @(5432, 4000, 8000, 8080, 5000, 11434)) {
    $result = Test-NetConnection $Hostname -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue
    Write-Output "TCP $port = $result"
    if ($result) { throw "Internal TCP port $port is unexpectedly reachable." }
}

$response = Invoke-WebRequest -UseBasicParsing -Uri "https://$Hostname/health" -TimeoutSec 15
if ($response.StatusCode -ne 200) { throw "HTTPS health returned $($response.StatusCode)." }
Write-Output "LAN client network and HTTPS validation passed."
