[CmdletBinding()]
param(
    [string]$BackupRoot,
    [ValidateRange(1, 365)]
    [int]$RetentionCount = 14
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
if (-not $BackupRoot) {
    $BackupRoot = Join-Path $projectRoot "backups"
} elseif (-not [IO.Path]::IsPathRooted($BackupRoot)) {
    $BackupRoot = Join-Path $projectRoot $BackupRoot
}
$backupRootFull = [IO.Path]::GetFullPath($BackupRoot).TrimEnd("\")
[IO.Directory]::CreateDirectory($backupRootFull) | Out-Null

Write-Warning "This script creates plaintext backups containing company data, credentials, and Caddy CA private keys."
Write-Warning "Use only an administrator-verified BitLocker-protected destination with NTFS access restricted to platform administrators."

$timestamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
$finalPath = Join-Path $backupRootFull $timestamp
$stagingPath = Join-Path $backupRootFull ".incomplete-$timestamp-$PID"
$postgresTemp = "/tmp/ctc-arch-backup-$PID.dump"
$openWebUITemp = "/tmp/ctc-arch-backup-$PID"
$caddyTemp = "/tmp/ctc-arch-backup-$PID"
$collaborationTemp = "/tmp/ctc-arch-collaboration-files-$PID.tar.gz"

function Invoke-Docker {
    param([Parameter(Mandatory)][string[]]$Arguments)
    & docker @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Docker command failed: docker $($Arguments[0]) ..."
    }
}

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

try {
    if (Test-Path -LiteralPath $finalPath) {
        throw "Backup already exists: $finalPath"
    }
    [IO.Directory]::CreateDirectory($stagingPath) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $stagingPath "postgres")) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $stagingPath "openwebui")) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $stagingPath "caddy")) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $stagingPath "collaboration")) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $stagingPath "config\litellm")) | Out-Null

    Invoke-Docker -Arguments @("info") | Out-Null
    $requiredContainers = @("ctc-postgres", "open-webui", "ctc-reverse-proxy", "ctc-admin-api")
    foreach ($container in $requiredContainers) {
        $running = (& docker inspect --format '{{.State.Running}}' $container 2>$null)
        if ($LASTEXITCODE -ne 0 -or $running -ne "true") {
            throw "Required container is not running: $container"
        }
    }

    $envPath = Join-Path $projectRoot ".env"
    $secretPath = Join-Path $projectRoot ".openwebui_secret_key"
    foreach ($requiredFile in @($envPath, $secretPath)) {
        if (-not (Test-Path -LiteralPath $requiredFile -PathType Leaf)) {
            throw "Required recovery file is missing: $requiredFile"
        }
    }
    $environment = Read-EnvFile -Path $envPath
    foreach ($key in @("POSTGRES_USER", "POSTGRES_DB")) {
        if (-not $environment.ContainsKey($key) -or -not $environment[$key]) {
            throw "Missing $key in .env"
        }
    }

    Write-Output "Backing up PostgreSQL with pg_dump..."
    Invoke-Docker -Arguments @(
        "exec", "ctc-postgres", "pg_dump",
        "-U", $environment["POSTGRES_USER"],
        "-d", $environment["POSTGRES_DB"],
        "--format=custom", "--no-owner", "--no-privileges",
        "--file=$postgresTemp"
    )
    Invoke-Docker -Arguments @("exec", "ctc-postgres", "pg_restore", "--list", $postgresTemp) | Out-Null
    Invoke-Docker -Arguments @("cp", "ctc-postgres`:$postgresTemp", (Join-Path $stagingPath "postgres\litellm.dump"))

    Write-Output "Creating online SQLite snapshots for Open WebUI..."
    $sqliteBackup = @'
import os
import pathlib
import sqlite3

source_root = pathlib.Path("/app/backend/data")
destination_root = pathlib.Path(os.environ["CTC_BACKUP_TEMP"])
databases = (
    pathlib.Path("webui.db"),
    pathlib.Path("vector_db/chroma.sqlite3"),
)

for relative_path in databases:
    source = source_root / relative_path
    if not source.exists():
        continue
    destination = destination_root / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
    destination_connection = sqlite3.connect(destination)
    try:
        source_connection.backup(destination_connection)
        result = destination_connection.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"SQLite integrity check failed for {relative_path}: {result}")
    finally:
        destination_connection.close()
        source_connection.close()
'@
    Invoke-Docker -Arguments @("exec", "open-webui", "mkdir", "-p", "$openWebUITemp/vector_db")
    $sqliteBackup | docker exec -i -e "CTC_BACKUP_TEMP=$openWebUITemp" open-webui python -
    if ($LASTEXITCODE -ne 0) {
        throw "Open WebUI SQLite backup failed."
    }

    Write-Output "Archiving remaining Open WebUI persistent files..."
    Invoke-Docker -Arguments @(
        "exec", "open-webui", "tar", "-czf", "$openWebUITemp/openwebui-files.tar.gz",
        "--exclude=./webui.db", "--exclude=./webui.db-wal", "--exclude=./webui.db-shm",
        "--exclude=./vector_db/chroma.sqlite3", "--exclude=./vector_db/chroma.sqlite3-wal",
        "--exclude=./vector_db/chroma.sqlite3-shm", "-C", "/app/backend/data", "."
    )
    Invoke-Docker -Arguments @("cp", "open-webui`:$openWebUITemp/.", (Join-Path $stagingPath "openwebui"))

    Write-Output "Archiving Caddy HTTPS state, including the internal CA..."
    Invoke-Docker -Arguments @("exec", "ctc-reverse-proxy", "mkdir", "-p", $caddyTemp)
    Invoke-Docker -Arguments @("exec", "ctc-reverse-proxy", "tar", "-czf", "$caddyTemp/caddy-data.tar.gz", "-C", "/data", ".")
    Invoke-Docker -Arguments @("exec", "ctc-reverse-proxy", "tar", "-czf", "$caddyTemp/caddy-config.tar.gz", "-C", "/config", ".")
    Invoke-Docker -Arguments @("exec", "ctc-reverse-proxy", "tar", "-tzf", "$caddyTemp/caddy-data.tar.gz") | Out-Null
    Invoke-Docker -Arguments @("exec", "ctc-reverse-proxy", "tar", "-tzf", "$caddyTemp/caddy-config.tar.gz") | Out-Null
    Invoke-Docker -Arguments @("cp", "ctc-reverse-proxy`:$caddyTemp/.", (Join-Path $stagingPath "caddy"))

    Write-Output "Archiving private collaboration project files..."
    Invoke-Docker -Arguments @("exec", "ctc-admin-api", "tar", "-czf", $collaborationTemp, "-C", "/data/collaboration-files", ".")
    Invoke-Docker -Arguments @("exec", "ctc-admin-api", "tar", "-tzf", $collaborationTemp) | Out-Null
    $collaborationArchive = Join-Path (Join-Path $stagingPath "collaboration") "files.tar.gz"
    Invoke-Docker -Arguments @("cp", "ctc-admin-api`:$collaborationTemp", $collaborationArchive)

    Write-Output "Backing up recovery configuration without displaying secrets..."
    Copy-Item -LiteralPath $envPath -Destination (Join-Path $stagingPath "config\.env")
    Copy-Item -LiteralPath $secretPath -Destination (Join-Path $stagingPath "config\.openwebui_secret_key")
    Copy-Item -LiteralPath (Join-Path $projectRoot "docker-compose.yml") -Destination (Join-Path $stagingPath "config\docker-compose.yml")
    Copy-Item -LiteralPath (Join-Path $projectRoot "Caddyfile") -Destination (Join-Path $stagingPath "config\Caddyfile")
    Copy-Item -LiteralPath (Join-Path $projectRoot "litellm\config.yaml") -Destination (Join-Path $stagingPath "config\litellm\config.yaml")

    $sourceArchive = Join-Path $stagingPath "config\platform-source.tar.gz"
    & tar.exe -czf $sourceArchive `
        --exclude="./backups" `
        --exclude="./.git" `
        --exclude="./admin-dashboard/node_modules" `
        --exclude="./admin-api/.venv" `
        --exclude="*/__pycache__" `
        --exclude="*.pyc" `
        --exclude="./.env" `
        --exclude="./.openwebui_secret_key" `
        -C $projectRoot .
    if ($LASTEXITCODE -ne 0) {
        throw "Platform source archive failed."
    }

    $webuiCountScript = @'
import json
import sqlite3

connection = sqlite3.connect("/app/backend/data/webui.db")
counts = {
    "users": connection.execute("select count(*) from user").fetchone()[0],
    "chats": connection.execute("select count(*) from chat").fetchone()[0],
    "settings": connection.execute("select count(*) from config").fetchone()[0],
}
print(json.dumps(counts))
'@
    $webuiCountsJson = $webuiCountScript | & docker exec -i open-webui python -
    if ($LASTEXITCODE -ne 0) { throw "Could not read Open WebUI backup counts." }
    $spendCountQuery = 'select count(*) from "LiteLLM_SpendLogs";'
    $spendCount = $spendCountQuery | & docker exec -i ctc-postgres psql `
        -U $environment["POSTGRES_USER"] `
        -d $environment["POSTGRES_DB"] `
        -At
    if ($LASTEXITCODE -ne 0) { throw "Could not read PostgreSQL backup count." }
    $collaborationProjectCountQuery = 'select count(*) from ctc_collab.projects;'
    $collaborationProjectCount = $collaborationProjectCountQuery | & docker exec -i ctc-postgres psql `
        -U $environment["POSTGRES_USER"] -d $environment["POSTGRES_DB"] -At
    if ($LASTEXITCODE -ne 0) { throw "Could not read collaboration project count." }
    $collaborationMessageCountQuery = 'select count(*) from ctc_collab.messages;'
    $collaborationMessageCount = $collaborationMessageCountQuery | & docker exec -i ctc-postgres psql `
        -U $environment["POSTGRES_USER"] -d $environment["POSTGRES_DB"] -At
    if ($LASTEXITCODE -ne 0) { throw "Could not read collaboration message count." }

    $files = Get-ChildItem -LiteralPath $stagingPath -Recurse -File | ForEach-Object {
        $relativePath = $_.FullName.Substring($stagingPath.Length).TrimStart([char[]]"\/")
        [ordered]@{
            path = $relativePath.Replace("\", "/")
            bytes = $_.Length
            sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
    $manifest = [ordered]@{
        format_version = 3
        created_at = (Get-Date).ToString("o")
        compose_project = "ctc_arch"
        retention_count = $RetentionCount
        data = [ordered]@{
            openwebui = ($webuiCountsJson | ConvertFrom-Json)
            litellm_spend_logs = [int64]$spendCount
            collaboration_projects = [int64]$collaborationProjectCount
            collaboration_messages = [int64]$collaborationMessageCount
            collaboration_files = [int64](& docker exec ctc-admin-api sh -c "find /data/collaboration-files -type f | wc -l")
        }
        files = @($files)
    }
    $manifestJson = $manifest | ConvertTo-Json -Depth 8
    $utf8WithoutBom = New-Object Text.UTF8Encoding($false)
    [IO.File]::WriteAllText((Join-Path $stagingPath "manifest.json"), $manifestJson, $utf8WithoutBom)

    Move-Item -LiteralPath $stagingPath -Destination $finalPath

    $backups = Get-ChildItem -LiteralPath $backupRootFull -Directory |
        Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}_\d{6}$' } |
        Sort-Object Name -Descending
    foreach ($expired in ($backups | Select-Object -Skip $RetentionCount)) {
        $expiredFull = [IO.Path]::GetFullPath($expired.FullName)
        if ([IO.Path]::GetDirectoryName($expiredFull).TrimEnd("\") -ne $backupRootFull) {
            throw "Retention safety check rejected path: $expiredFull"
        }
        Write-Output "Removing expired backup: $($expired.Name)"
        Remove-Item -LiteralPath $expiredFull -Recurse -Force
    }

    Write-Output "Backup completed successfully: $finalPath"
} catch {
    if (Test-Path -LiteralPath $stagingPath) {
        $stagingFull = [IO.Path]::GetFullPath($stagingPath)
        if ([IO.Path]::GetDirectoryName($stagingFull).TrimEnd("\") -eq $backupRootFull) {
            Remove-Item -LiteralPath $stagingFull -Recurse -Force
        }
    }
    Write-Error "Backup failed: $($_.Exception.Message)"
    throw
} finally {
    & docker exec ctc-postgres rm -f $postgresTemp 2>$null | Out-Null
    & docker exec open-webui rm -rf $openWebUITemp 2>$null | Out-Null
    & docker exec ctc-reverse-proxy rm -rf $caddyTemp 2>$null | Out-Null
    & docker exec ctc-admin-api rm -f $collaborationTemp 2>$null | Out-Null
}
