<#
.SYNOPSIS
  Safely update a CTC ARCH installation to a Git ref, with a recorded rollback point.

.DESCRIPTION
  1. requires a clean Git working tree and an existing target ref;
  2. runs a full backup (Backup-CTCArch.ps1);
  3. tags every locally built image as rollback-<timestamp> and writes a rollback
     record (previous commit, image IDs, Alembic revision) under backups/;
  4. checks out the target ref (detached), builds the images, recreates changed
     services with `docker compose up -d` (volumes are never touched);
  5. runs the startup verifier (all services healthy + HTTPS probe).
  On failure it stops and prints the exact Undo-CTCArchUpdate.ps1 command.
  -DryRun performs the checks and prints the plan without changing anything.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$Ref,
    [switch]$ConfirmUpdate,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$compose = Join-Path $projectRoot "docker-compose.yml"
$builtImages = [ordered]@{
    "ai-router" = "ctc-arch/ai-router:1.0"
    "admin-api" = "ctc-arch/admin-api:1.0"
    "admin-dashboard" = "ctc-arch/admin-dashboard:1.0"
    "artifact-service" = "ctc-arch/artifact-service:1.0"
    "open-webui" = "ctc-arch/open-webui:0.11.0"
    "reverse-proxy" = "ctc-arch/caddy:local"
}

function Invoke-Checked([string]$what, [scriptblock]$block) {
    & $block
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)." }
}

Push-Location $projectRoot
try {
    if (@(& git status --porcelain --untracked-files=no).Count -gt 0) { throw "Working tree has uncommitted changes; commit or stash them first." }
    $current = (& git rev-parse HEAD).Trim()
    $target = (& git rev-parse --verify "$Ref^{commit}" 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $target) { throw "Target ref '$Ref' does not exist locally (git fetch first)." }
    $target = $target.Trim()
    $alembic = (& docker exec ctc-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select version_num from ctc_collab.alembic_version"' 2>$null)
    $images = [ordered]@{}
    foreach ($service in $builtImages.Keys) {
        $id = (& docker image inspect $builtImages[$service] --format '{{.Id}}' 2>$null)
        if ($LASTEXITCODE -ne 0) { throw "Image $($builtImages[$service]) not found." }
        $images[$service] = [ordered]@{ image = $builtImages[$service]; id = $id.Trim() }
    }
    $timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $rollbackTag = "rollback-$timestamp"
    Write-Output "Current commit : $current"
    Write-Output "Target commit  : $target ($Ref)"
    Write-Output "Alembic        : $alembic"
    Write-Output "Rollback tag   : $rollbackTag for $($builtImages.Count) images"
    Write-Output "Changed files  :"
    & git diff --stat $current $target | Select-Object -Last 1
    if ($DryRun) { Write-Output "Dry run: nothing was changed."; return }
    if (-not $ConfirmUpdate) { throw "Pass -ConfirmUpdate to perform the update." }

    Invoke-Checked "Pre-update backup" { & (Join-Path $projectRoot "scripts\backup\Backup-CTCArch.ps1") }
    foreach ($service in $images.Keys) {
        $repository = $images[$service].image.Split(":")[0]
        Invoke-Checked "Tagging $service" { & docker tag $images[$service].id "${repository}:$rollbackTag" }
    }
    $record = [ordered]@{
        created_at = (Get-Date).ToString("o"); previous_commit = $current; target_commit = $target
        rollback_tag = $rollbackTag; alembic_before = $alembic; images = $images
    }
    $recordPath = Join-Path $projectRoot "backups\update-$timestamp.json"
    [IO.File]::WriteAllText($recordPath, ($record | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
    Write-Output "Rollback record: $recordPath"

    try {
        Invoke-Checked "git checkout" { & git checkout --detach $target }
        Invoke-Checked "docker compose build" { & docker compose -f $compose build }
        Invoke-Checked "docker compose up" { & docker compose -f $compose up -d }
        Invoke-Checked "Startup verification" { & (Join-Path $projectRoot "scripts\startup\Start-CTCArch.ps1") }
    } catch {
        Write-Warning "Update failed: $($_.Exception.Message)"
        Write-Warning "Roll back with: .\scripts\deployment\Undo-CTCArchUpdate.ps1 -RecordPath '$recordPath' -ConfirmRollback"
        throw
    }
    Write-Output "Update to $target completed and verified. Run the restore drill on the pre-update backup at the next maintenance window."
} finally {
    Pop-Location
}
