[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$BackupPath
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$backupFull = (Resolve-Path -LiteralPath $BackupPath).Path
$manifestPath = Join-Path $backupFull "manifest.json"
$postgresDump = Join-Path $backupFull "postgres\litellm.dump"
$openWebUIPath = Join-Path $backupFull "openwebui"
$caddyPath = Join-Path $backupFull "caddy"
$collaborationPath = Join-Path $backupFull "collaboration"
$requiredFiles = @(
    $manifestPath,
    $postgresDump,
    (Join-Path $openWebUIPath "webui.db"),
    (Join-Path $openWebUIPath "openwebui-files.tar.gz")
    (Join-Path $caddyPath "caddy-data.tar.gz")
    (Join-Path $caddyPath "caddy-config.tar.gz")
)
foreach ($path in $requiredFiles) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Restore drill requires missing file: $path"
    }
}

$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.format_version -notin @(2, 3)) {
    throw "Unsupported backup format version: $($manifest.format_version)"
}
if ($manifest.format_version -ge 3 -and -not (Test-Path -LiteralPath (Join-Path $collaborationPath "files.tar.gz") -PathType Leaf)) {
    throw "Restore drill requires missing collaboration/files.tar.gz"
}
foreach ($file in $manifest.files) {
    $path = Join-Path $backupFull ($file.path.Replace("/", "\"))
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Manifest file is missing: $($file.path)"
    }
    $actualHash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $file.sha256) {
        throw "Checksum mismatch: $($file.path)"
    }
}

$suffix = "$PID-$([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())"
$scratchContainer = "ctc-stage2-restore-pg-$suffix".ToLowerInvariant()
$scratchVolume = "ctc-stage2-restore-pgdata-$suffix".ToLowerInvariant()
$scratchOpenWebUIVolume = "ctc-stage2-restore-webui-$suffix".ToLowerInvariant()
$scratchCaddyDataVolume = "ctc-stage3-restore-caddy-data-$suffix".ToLowerInvariant()
$scratchCaddyConfigVolume = "ctc-stage3-restore-caddy-config-$suffix".ToLowerInvariant()
$scratchCollaborationVolume = "ctc-stage3-restore-collaboration-$suffix".ToLowerInvariant()
$postgresImage = "postgres@sha256:e38411452a464af89e5adadb8d223bf53b898d47d6ef918b2d58c08707350449"
$openWebUIImage = "ctc-arch/open-webui:0.11.0"

function New-SecureToken {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
}

try {
    if ($manifest.format_version -ge 3) {
        Write-Output "Restoring collaboration files into an isolated volume..."
        & docker volume create $scratchCollaborationVolume | Out-Null
        & docker run --rm --entrypoint sh `
            --mount "type=volume,source=$scratchCollaborationVolume,target=/data" `
            --mount "type=bind,source=$collaborationPath,target=/backup,readonly" `
            ctc-arch/admin-api:1.0 -c "tar -xzf /backup/files.tar.gz -C /data"
        if ($LASTEXITCODE -ne 0) { throw "Could not restore collaboration files." }
        $restoredFileCount = & docker run --rm --entrypoint sh --mount "type=volume,source=$scratchCollaborationVolume,target=/data" ctc-arch/admin-api:1.0 -c "find /data -type f | wc -l"
        if ([int64]$restoredFileCount -ne [int64]$manifest.data.collaboration_files) { throw "Collaboration file count differs from manifest." }
    }
    Write-Output "Restoring Caddy HTTPS state into isolated Docker volumes..."
    & docker volume create $scratchCaddyDataVolume | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not create scratch Caddy data volume." }
    & docker volume create $scratchCaddyConfigVolume | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not create scratch Caddy config volume." }
    $restoreCaddy = @'
set -eu
tar -xzf /backup/caddy-data.tar.gz -C /data
tar -xzf /backup/caddy-config.tar.gz -C /config
test -s /data/caddy/pki/authorities/local/root.crt
test -s /data/caddy/pki/authorities/local/root.key
'@
    $restoreCaddy = $restoreCaddy.Replace("`r", "")
    & docker run --rm --entrypoint sh `
        --mount "type=volume,source=$scratchCaddyDataVolume,target=/data" `
        --mount "type=volume,source=$scratchCaddyConfigVolume,target=/config" `
        --mount "type=bind,source=$caddyPath,target=/backup,readonly" `
        ctc-arch/caddy:local -c $restoreCaddy
    if ($LASTEXITCODE -ne 0) { throw "Could not validate restored Caddy HTTPS state." }

    Write-Output "Restoring Open WebUI into isolated Docker volume $scratchOpenWebUIVolume..."
    & docker volume create $scratchOpenWebUIVolume | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not create scratch Open WebUI volume." }
    $restoreOpenWebUI = @'
set -eu
tar -xzf /backup/openwebui-files.tar.gz -C /data
cp /backup/webui.db /data/webui.db
mkdir -p /data/vector_db
if [ -f /backup/vector_db/chroma.sqlite3 ]; then
    cp /backup/vector_db/chroma.sqlite3 /data/vector_db/chroma.sqlite3
fi
rm -f /data/webui.db-wal /data/webui.db-shm
rm -f /data/vector_db/chroma.sqlite3-wal /data/vector_db/chroma.sqlite3-shm
'@
    $restoreOpenWebUI | docker run --rm -i --entrypoint sh `
        --mount "type=volume,source=$scratchOpenWebUIVolume,target=/data" `
        --mount "type=bind,source=$openWebUIPath,target=/backup,readonly" `
        $openWebUIImage -
    if ($LASTEXITCODE -ne 0) { throw "Could not restore Open WebUI into scratch volume." }

    $sqliteValidation = @'
import json
import pathlib
import sqlite3

root = pathlib.Path("/data")
webui = sqlite3.connect(f"file:{root / 'webui.db'}?mode=ro", uri=True)
try:
    result = {
        "integrity": webui.execute("PRAGMA integrity_check").fetchone()[0],
        "users": webui.execute("SELECT count(*) FROM user").fetchone()[0],
        "chats": webui.execute("SELECT count(*) FROM chat").fetchone()[0],
        "settings": webui.execute("SELECT count(*) FROM config").fetchone()[0],
    }
finally:
    webui.close()

chroma_path = root / "vector_db" / "chroma.sqlite3"
if chroma_path.exists():
    chroma = sqlite3.connect(f"file:{chroma_path}?mode=ro", uri=True)
    try:
        result["chroma_integrity"] = chroma.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        chroma.close()

print(json.dumps(result))
'@
    $sqliteResult = $sqliteValidation | docker run --rm -i --entrypoint python `
        --mount "type=volume,source=$scratchOpenWebUIVolume,target=/data" `
        $openWebUIImage -
    if ($LASTEXITCODE -ne 0) { throw "Open WebUI SQLite validation failed." }
    $sqlite = $sqliteResult | ConvertFrom-Json
    if ($sqlite.integrity -ne "ok" -or ($sqlite.PSObject.Properties.Name -contains "chroma_integrity" -and $sqlite.chroma_integrity -ne "ok")) {
        throw "A restored SQLite database failed its integrity check."
    }
    foreach ($field in @("users", "chats", "settings")) {
        if ([int64]$sqlite.$field -ne [int64]$manifest.data.openwebui.$field) {
            throw "Open WebUI $field count differs from the backup manifest."
        }
    }

    Write-Output "Restoring PostgreSQL into isolated container $scratchContainer..."
    $scratchPassword = New-SecureToken
    & docker volume create $scratchVolume | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not create scratch PostgreSQL volume." }
    & docker run -d --name $scratchContainer --restart=no `
        -e "POSTGRES_USER=restore_user" `
        -e "POSTGRES_PASSWORD=$scratchPassword" `
        -e "POSTGRES_DB=restore_db" `
        -v "${scratchVolume}:/var/lib/postgresql/data" `
        $postgresImage | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not start scratch PostgreSQL container." }

    $ready = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        & docker exec $scratchContainer pg_isready -U restore_user -d restore_db 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "Scratch PostgreSQL did not become ready." }

    & docker cp $postgresDump "${scratchContainer}:/tmp/litellm.dump"
    if ($LASTEXITCODE -ne 0) { throw "Could not copy PostgreSQL dump into scratch container." }
    & docker exec $scratchContainer pg_restore --exit-on-error --no-owner --no-privileges `
        -U restore_user -d restore_db /tmp/litellm.dump
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL scratch restore failed." }
    $restoredSpendCount = & docker exec $scratchContainer psql -U restore_user -d restore_db -Atc 'select count(*) from "LiteLLM_SpendLogs";'
    if ($LASTEXITCODE -ne 0) { throw "Could not validate restored LiteLLM usage data." }
    if ([int64]$restoredSpendCount -ne [int64]$manifest.data.litellm_spend_logs) {
        throw "Restored LiteLLM spend-log count differs from the backup manifest."
    }

    if ($null -ne $manifest.data.collaboration_projects) {
        $restoredProjectCount = & docker exec $scratchContainer psql -U restore_user -d restore_db -Atc 'select count(*) from ctc_collab.projects;'
        $restoredMessageCount = & docker exec $scratchContainer psql -U restore_user -d restore_db -Atc 'select count(*) from ctc_collab.messages;'
        if ($LASTEXITCODE -ne 0) { throw "Could not validate restored collaboration data." }
        if ([int64]$restoredProjectCount -ne [int64]$manifest.data.collaboration_projects -or
            [int64]$restoredMessageCount -ne [int64]$manifest.data.collaboration_messages) {
            throw "Restored collaboration counts differ from the backup manifest."
        }
    }

    Write-Output "Restore drill passed: users=$($sqlite.users), chats=$($sqlite.chats), settings=$($sqlite.settings), spend_logs=$restoredSpendCount, collaboration_projects=$restoredProjectCount, collaboration_messages=$restoredMessageCount"
} finally {
    if ($scratchContainer -match '^ctc-stage2-restore-pg-') {
        & docker rm -f $scratchContainer 2>$null | Out-Null
    }
    if ($scratchVolume -match '^ctc-stage2-restore-pgdata-') {
        & docker volume rm $scratchVolume 2>$null | Out-Null
    }
    if ($scratchOpenWebUIVolume -match '^ctc-stage2-restore-webui-') {
        & docker volume rm $scratchOpenWebUIVolume 2>$null | Out-Null
    }
    if ($scratchCaddyDataVolume -match '^ctc-stage3-restore-caddy-data-') {
        & docker volume rm $scratchCaddyDataVolume 2>$null | Out-Null
    }
    if ($scratchCaddyConfigVolume -match '^ctc-stage3-restore-caddy-config-') {
        & docker volume rm $scratchCaddyConfigVolume 2>$null | Out-Null
    }
    if ($scratchCollaborationVolume -match '^ctc-stage3-restore-collaboration-') {
        & docker volume rm $scratchCollaborationVolume 2>$null | Out-Null
    }
}
