# Stops and removes the experimental premium UI v2 containers.
# The copied volume is kept unless -RemoveVolume is passed. Production is untouched.
param([switch]$RemoveVolume)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

docker compose -f docker-compose.experimental.yml down
if ($RemoveVolume) {
    docker volume rm open-webui-experimental
    Write-Host "Removed volume open-webui-experimental."
}
Write-Host "Experimental stack stopped. Production is unaffected."
