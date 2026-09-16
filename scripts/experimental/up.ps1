# Builds and starts the experimental premium UI v2 stack on https://localhost:8443.
# Production containers, images and volumes are not modified.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

if (-not (docker volume ls --format '{{.Name}}' | Select-String -Quiet "^open-webui-experimental$")) {
    Write-Host "Experimental volume missing — creating a copy of production data first."
    & (Join-Path $PSScriptRoot "prepare-volume.ps1")
}

docker compose -f docker-compose.experimental.yml build
docker compose -f docker-compose.experimental.yml up -d
Write-Host ""
Write-Host "Experimental UI:      https://localhost:8443"
Write-Host "Admin dashboard:      https://localhost:8443/admin/"
Write-Host "Production (untouched): https://ai.ctc-arch.local"
