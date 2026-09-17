<#
.SYNOPSIS
  Roll back an update recorded by Update-CTCArch.ps1 (code + images; data untouched).

.DESCRIPTION
  Re-points each image tag to the image ID saved in the rollback record, checks out
  the previous commit and recreates the affected services, then runs the startup
  verifier. Volumes are never touched.

  Database migrations are forward-only. If the Alembic revision changed during the
  update, older code may not match the newer schema: the script refuses unless
  -AcceptNewerSchema is given; the safe alternative is a restore of the pre-update
  backup (Restore-CTCArch.ps1).

  -Services limits the rollback to specific services (images only, no Git checkout),
  e.g. to revert one component.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$RecordPath,
    [switch]$ConfirmRollback,
    [switch]$AcceptNewerSchema,
    [string[]]$Services
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$compose = Join-Path $projectRoot "docker-compose.yml"
$record = Get-Content -LiteralPath $RecordPath -Raw | ConvertFrom-Json
if (-not $ConfirmRollback) { throw "Pass -ConfirmRollback to roll back." }

$selected = @($record.images.PSObject.Properties.Name)
if ($Services) {
    $unknown = @($Services | Where-Object { $_ -notin $selected })
    if ($unknown.Count) { throw "Unknown service(s) in record: $($unknown -join ', ')" }
    $selected = $Services
}

$alembicNow = (& docker exec ctc-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select version_num from ctc_collab.alembic_version"' 2>$null)
if (-not $Services -and "$alembicNow".Trim() -ne "$($record.alembic_before)".Trim() -and -not $AcceptNewerSchema) {
    throw "Database schema moved from '$($record.alembic_before)' to '$alembicNow' during the update. Restore the pre-update backup instead, or pass -AcceptNewerSchema if the old code is known to be compatible."
}

Push-Location $projectRoot
try {
    foreach ($service in $selected) {
        $entry = $record.images.$service
        & docker image inspect $entry.id --format '{{.Id}}' 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Saved image for $service ($($entry.id)) no longer exists." }
        & docker tag $entry.id $entry.image
        if ($LASTEXITCODE -ne 0) { throw "Could not re-tag $service." }
        Write-Output "Re-tagged $($entry.image) to the pre-update image."
    }
    if (-not $Services) {
        & git checkout --detach $record.previous_commit
        if ($LASTEXITCODE -ne 0) { throw "git checkout of the previous commit failed." }
    }
    & docker compose -f $compose up -d --no-build --force-recreate @selected
    if ($LASTEXITCODE -ne 0) { throw "Recreating services failed." }
    & (Join-Path $projectRoot "scripts\startup\Start-CTCArch.ps1")
    if ($LASTEXITCODE -ne 0) { throw "Startup verification failed after rollback." }
    Write-Output "Rollback completed and verified for: $($selected -join ', ')"
} finally {
    Pop-Location
}
