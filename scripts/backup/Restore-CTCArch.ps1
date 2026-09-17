[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$BackupPath,

    [Parameter(Mandatory)]
    [switch]$ConfirmRestore,

    [switch]$RestoreSecrets
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$backupFull = (Resolve-Path -LiteralPath $BackupPath).Path
$manifestPath = Join-Path $backupFull "manifest.json"
$postgresDump = Join-Path $backupFull "postgres\litellm.dump"
$openWebUIPath = Join-Path $backupFull "openwebui"
$caddyPath = Join-Path $backupFull "caddy"
$collaborationPath = Join-Path $backupFull "collaboration"
$configPath = Join-Path $backupFull "config"
$postgresTemp = "/tmp/ctc-arch-live-restore-$PID.dump"

function Read-EnvFile {
    param([Parameter(Mandatory)][string]$Path)
    $result = @{}
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if ($line -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            $result[$Matches[1]] = $Matches[2]
        }
    }
    return $result
}

foreach ($required in @(
    $manifestPath,
    $postgresDump,
    (Join-Path $openWebUIPath "webui.db"),
    (Join-Path $openWebUIPath "openwebui-files.tar.gz"),
    (Join-Path $caddyPath "caddy-data.tar.gz"),
    (Join-Path $caddyPath "caddy-config.tar.gz"),
    (Join-Path $configPath "docker-compose.yml"),
    (Join-Path $configPath "Caddyfile"),
    (Join-Path $configPath "litellm\config.yaml")
)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Restore requires missing file: $required"
    }
}

$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.format_version -notin @(2, 3)) {
    throw "Unsupported backup format version: $($manifest.format_version)"
}
if ($manifest.format_version -ge 3 -and -not (Test-Path -LiteralPath (Join-Path $collaborationPath "files.tar.gz") -PathType Leaf)) {
    throw "Restore requires missing collaboration/files.tar.gz"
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

if (-not $ConfirmRestore) {
    throw "Live restore requires the explicit -ConfirmRestore switch."
}

Write-Warning "This will overwrite the live PostgreSQL data (LiteLLM and collaboration), collaboration files, Open WebUI volume, and Caddy HTTPS state."
Write-Warning "A new safety backup will be created first. No automatic rollback is attempted."
$confirmation = Read-Host "Type RESTORE CTC-ARCH to continue"
if ($confirmation -cne "RESTORE CTC-ARCH") {
    throw "Restore cancelled; confirmation text did not match."
}

$currentEnvPath = Join-Path $projectRoot ".env"
$currentEnvironment = Read-EnvFile -Path $currentEnvPath
foreach ($key in @("POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD")) {
    if (-not $currentEnvironment.ContainsKey($key)) { throw "Current .env is missing $key" }
}

$backupEnvironment = $null
if ($RestoreSecrets) {
    $backupEnvPath = Join-Path $configPath ".env"
    $backupSecretPath = Join-Path $configPath ".openwebui_secret_key"
    foreach ($requiredSecret in @($backupEnvPath, $backupSecretPath)) {
        if (-not (Test-Path -LiteralPath $requiredSecret -PathType Leaf)) {
            throw "Secret restore requires missing file: $requiredSecret. Backups since format 4 exclude secrets: import them with Import-CTCArchSecrets.ps1 and run the restore without -RestoreSecrets."
        }
    }
    $backupEnvironment = Read-EnvFile -Path $backupEnvPath
    foreach ($key in @("POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD")) {
        if (-not $backupEnvironment.ContainsKey($key)) { throw "Backup .env is missing $key" }
    }
    if ($backupEnvironment["POSTGRES_USER"] -ne $currentEnvironment["POSTGRES_USER"] -or
        $backupEnvironment["POSTGRES_DB"] -ne $currentEnvironment["POSTGRES_DB"]) {
        throw "This live restore cannot change the PostgreSQL role or database name."
    }
}

Write-Output "Creating a pre-restore safety backup..."
& (Join-Path $PSScriptRoot "Backup-CTCArch.ps1")
if ($LASTEXITCODE -ne 0) { throw "Pre-restore safety backup failed." }

$servicesStopped = $false
try {
    $volumeName = (& docker volume inspect open-webui --format '{{.Name}}').Trim()
    if ($LASTEXITCODE -ne 0 -or $volumeName -ne "open-webui") {
        throw "Open WebUI volume safety check failed."
    }
    $caddyDataVolume = (& docker volume inspect ctc_arch_caddy_data --format '{{.Name}}').Trim()
    $caddyConfigVolume = (& docker volume inspect ctc_arch_caddy_config --format '{{.Name}}').Trim()
    if ($LASTEXITCODE -ne 0 -or $caddyDataVolume -ne "ctc_arch_caddy_data" -or $caddyConfigVolume -ne "ctc_arch_caddy_config") {
        throw "Caddy volume safety check failed."
    }
    $collaborationVolume = (& docker volume inspect ctc_arch_collaboration_files --format '{{.Name}}').Trim()
    if ($LASTEXITCODE -ne 0 -or $collaborationVolume -ne "ctc_arch_collaboration_files") {
        throw "Collaboration file volume safety check failed."
    }

    Write-Output "Stopping services that can write persistent application data..."
    & docker compose -f (Join-Path $projectRoot "docker-compose.yml") stop reverse-proxy collaboration-worker admin-api open-webui ai-router litellm
    if ($LASTEXITCODE -ne 0) { throw "Could not stop dependent services." }
    $servicesStopped = $true

    Write-Output "Restoring PostgreSQL with pg_restore..."
    & docker cp $postgresDump "ctc-postgres`:$postgresTemp"
    if ($LASTEXITCODE -ne 0) { throw "Could not copy PostgreSQL dump." }
    & docker exec ctc-postgres pg_restore --clean --if-exists --exit-on-error `
        --no-owner --no-privileges `
        -U $currentEnvironment["POSTGRES_USER"] `
        -d $currentEnvironment["POSTGRES_DB"] `
        $postgresTemp
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL restore failed." }

    Write-Output "Replacing the Open WebUI volume from the validated backup..."
    $restoreVolume = @'
set -eu
find /data -mindepth 1 -maxdepth 1 -exec rm -rf -- {} \;
tar -xzf /backup/openwebui-files.tar.gz -C /data
cp /backup/webui.db /data/webui.db
mkdir -p /data/vector_db
if [ -f /backup/vector_db/chroma.sqlite3 ]; then
    cp /backup/vector_db/chroma.sqlite3 /data/vector_db/chroma.sqlite3
fi
rm -f /data/webui.db-wal /data/webui.db-shm
rm -f /data/vector_db/chroma.sqlite3-wal /data/vector_db/chroma.sqlite3-shm
'@
    $restoreVolume | docker run --rm -i --entrypoint sh `
        --mount "type=volume,source=open-webui,target=/data" `
        --mount "type=bind,source=$openWebUIPath,target=/backup,readonly" `
        ctc-arch/open-webui:0.11.0 -
    if ($LASTEXITCODE -ne 0) { throw "Open WebUI volume restore failed." }

    if ($manifest.format_version -ge 3) {
        Write-Output "Replacing private collaboration files from the validated backup..."
        $restoreCollaboration = @'
set -eu
find /data -mindepth 1 -maxdepth 1 -exec rm -rf -- {} \;
tar -xzf /backup/files.tar.gz -C /data
'@
        $restoreCollaboration = $restoreCollaboration.Replace("`r", "")
        & docker run --rm --entrypoint sh `
            --mount "type=volume,source=ctc_arch_collaboration_files,target=/data" `
            --mount "type=bind,source=$collaborationPath,target=/backup,readonly" `
            ctc-arch/admin-api:1.0 -c $restoreCollaboration
        if ($LASTEXITCODE -ne 0) { throw "Collaboration file restore failed." }
    }

    Write-Output "Replacing Caddy HTTPS state from the validated backup..."
    $restoreCaddy = @'
set -eu
find /data -mindepth 1 -maxdepth 1 -exec rm -rf -- {} \;
find /config -mindepth 1 -maxdepth 1 -exec rm -rf -- {} \;
tar -xzf /backup/caddy-data.tar.gz -C /data
tar -xzf /backup/caddy-config.tar.gz -C /config
test -s /data/caddy/pki/authorities/local/root.crt
test -s /data/caddy/pki/authorities/local/root.key
'@
    $restoreCaddy = $restoreCaddy.Replace("`r", "")
    & docker run --rm --entrypoint sh `
        --mount "type=volume,source=ctc_arch_caddy_data,target=/data" `
        --mount "type=volume,source=ctc_arch_caddy_config,target=/config" `
        --mount "type=bind,source=$caddyPath,target=/backup,readonly" `
        ctc-arch/caddy:local -c $restoreCaddy
    if ($LASTEXITCODE -ne 0) { throw "Caddy HTTPS state restore failed." }

    Write-Output "Restoring platform configuration..."
    Copy-Item -LiteralPath (Join-Path $configPath "docker-compose.yml") -Destination (Join-Path $projectRoot "docker-compose.yml") -Force
    Copy-Item -LiteralPath (Join-Path $configPath "Caddyfile") -Destination (Join-Path $projectRoot "Caddyfile") -Force
    Copy-Item -LiteralPath (Join-Path $configPath "litellm\config.yaml") -Destination (Join-Path $projectRoot "litellm\config.yaml") -Force

    if ($RestoreSecrets) {
        Write-Output "Restoring secret files without displaying their values..."
        $role = $currentEnvironment["POSTGRES_USER"].Replace('"', '""')
        $password = $backupEnvironment["POSTGRES_PASSWORD"].Replace("'", "''")
        $alterRole = "ALTER ROLE `"$role`" WITH PASSWORD '$password';"
        $alterRole | docker exec -i ctc-postgres psql -v ON_ERROR_STOP=1 `
            -U $currentEnvironment["POSTGRES_USER"] -d $currentEnvironment["POSTGRES_DB"] | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not align the restored PostgreSQL credential." }
        Copy-Item -LiteralPath (Join-Path $configPath ".env") -Destination $currentEnvPath -Force
        Copy-Item -LiteralPath (Join-Path $configPath ".openwebui_secret_key") `
            -Destination (Join-Path $projectRoot ".openwebui_secret_key") -Force
    }

    Write-Output "Starting the restored platform..."
    $expectedServiceCount = @(& docker compose -f (Join-Path $projectRoot "docker-compose.yml") config --services).Count
    if ($LASTEXITCODE -ne 0 -or $expectedServiceCount -eq 0) { throw "Compose configuration is invalid after restore." }
    & docker compose -f (Join-Path $projectRoot "docker-compose.yml") up -d
    if ($LASTEXITCODE -ne 0) { throw "Compose failed to start after restore." }

    $healthy = $false
    for ($attempt = 1; $attempt -le 60; $attempt++) {
        $services = @(& docker compose -f (Join-Path $projectRoot "docker-compose.yml") ps --format json | ForEach-Object { $_ | ConvertFrom-Json })
        if ($LASTEXITCODE -eq 0 -and $services.Count -eq $expectedServiceCount -and
            -not ($services | Where-Object { $_.State -ne "running" -or ($_.Health -and $_.Health -ne "healthy") })) {
            $healthy = $true
            break
        }
        Start-Sleep -Seconds 5
    }
    if (-not $healthy) { throw "Restored services did not all become healthy." }

    # Backups blank credentials stored in Open WebUI settings; re-apply the
    # service key from the current .env (reuses the existing key, no rotation).
    Write-Output "Re-applying the internal service key to Open WebUI settings..."
    & (Join-Path $projectRoot "scripts\security\Set-CTCArchInternalServiceKey.ps1")
    if ($LASTEXITCODE -ne 0) { throw "Could not re-apply the internal service key after restore." }

    Write-Output "Restore completed and the platform is healthy."
} catch {
    Write-Warning "Restore did not complete: $($_.Exception.Message)"
    Write-Warning "Use the pre-restore backup reported above for manual recovery."
    if ($servicesStopped) {
        & docker compose -f (Join-Path $projectRoot "docker-compose.yml") up -d 2>$null | Out-Null
    }
    throw
} finally {
    & docker exec ctc-postgres rm -f $postgresTemp 2>$null | Out-Null
}
