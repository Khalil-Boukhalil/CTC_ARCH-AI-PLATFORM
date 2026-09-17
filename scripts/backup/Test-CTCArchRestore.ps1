[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$BackupPath,
    # Skip starting the restored Open WebUI/Admin API (structural checks only).
    [switch]$SkipApplicationCheck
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
if ($manifest.format_version -notin @(2, 3, 4)) {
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
$scanInput = $null
$scratchContainer = "ctc-stage2-restore-pg-$suffix".ToLowerInvariant()
$scratchVolume = "ctc-stage2-restore-pgdata-$suffix".ToLowerInvariant()
$scratchOpenWebUIVolume = "ctc-stage2-restore-webui-$suffix".ToLowerInvariant()
$scratchCaddyDataVolume = "ctc-stage3-restore-caddy-data-$suffix".ToLowerInvariant()
$scratchCaddyConfigVolume = "ctc-stage3-restore-caddy-config-$suffix".ToLowerInvariant()
$scratchCollaborationVolume = "ctc-stage3-restore-collaboration-$suffix".ToLowerInvariant()
$scratchNetwork = "ctc-stage4-restore-net-$suffix".ToLowerInvariant()
$scratchWebUIContainer = "ctc-stage4-restore-webui-$suffix".ToLowerInvariant()
$scratchAdminApiContainer = "ctc-stage4-restore-adminapi-$suffix".ToLowerInvariant()
$scratchRedisContainer = "ctc-stage4-restore-redis-$suffix".ToLowerInvariant()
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

    if ($manifest.format_version -ge 4) {
        Write-Output "Verifying restored uploads against backup checksums..."
        $uploadsCheck = @'
import hashlib, json, pathlib
inventory = json.load(open("/backup/uploads-inventory.json"))
bad = []
for relative, meta in inventory["files"].items():
    path = pathlib.Path("/data") / relative
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != meta["sha256"]:
        bad.append(relative)
missing_records = [r["id"] for r in inventory["file_records"] if not (pathlib.Path("/data") / r["path"]).is_file()]
print(json.dumps({"checked": len(inventory["files"]), "mismatched": len(bad), "records_without_content": len(missing_records)}))
'@
        $uploadsResult = $uploadsCheck | docker run --rm -i --entrypoint python `
            --mount "type=volume,source=$scratchOpenWebUIVolume,target=/data,readonly" `
            --mount "type=bind,source=$openWebUIPath,target=/backup,readonly" `
            $openWebUIImage - | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or [int64]$uploadsResult.mismatched -ne 0 -or [int64]$uploadsResult.records_without_content -ne 0 -or
            [int64]$uploadsResult.checked -ne [int64]$manifest.data.openwebui_uploads.upload_files) {
            throw "Restored uploads do not match the backup checksums."
        }
        Write-Output "Uploads verified: $($uploadsResult.checked) files, 0 mismatches, 0 records without content."

        Write-Output "Scanning backup artifacts for service secret values..."
        $projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
        $envPath = Join-Path $projectRoot ".env"
        if ((-not $manifest.secrets_included) -and (Test-Path -LiteralPath $envPath)) {
            $secretValues = foreach ($line in [IO.File]::ReadAllLines($envPath)) {
                if ($line -match '^(LITELLM_MASTER_KEY|CTC_INTERNAL_API_KEY|POSTGRES_PASSWORD|OPENAI_API_KEY|OPENROUTER_API_KEY)=(.{12,})$') { $Matches[2] }
            }
            $secretScan = @'
import pathlib, sys, tarfile
needles = [line.strip().encode() for line in sys.stdin.read().splitlines() if line.strip()]
hits = []

def contains(blob):
    return any(needle in blob for needle in needles)

for path in pathlib.Path("/backup").rglob("*"):
    if not path.is_file():
        continue
    name = str(path.relative_to("/backup"))
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                if member.isfile() and contains(archive.extractfile(member).read()):
                    hits.append(f"{name}:{member.name}")
    elif contains(path.read_bytes()):
        hits.append(name)
print("\n".join(hits))
'@
            $scanInput = ($secretValues -join "`n")
            $scanFile = Join-Path ([IO.Path]::GetTempPath()) "ctc-drill-scan-$suffix.py"
            [IO.File]::WriteAllText($scanFile, $secretScan)
            try {
                $secretHits = $scanInput | docker run --rm -i --entrypoint python `
                    --mount "type=bind,source=$backupFull,target=/backup,readonly" `
                    --mount "type=bind,source=$scanFile,target=/scan.py,readonly" `
                    $openWebUIImage /scan.py
            } finally {
                Remove-Item -LiteralPath $scanFile -Force -ErrorAction SilentlyContinue
            }
            if ($LASTEXITCODE -ne 0) { throw "Secret scan failed to run." }
            if ($secretHits) { throw "Backup contains current service secret values in: $($secretHits -join ', ')" }
            Write-Output "Secret scan: no current service secret value found in any backup artifact."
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

    if ($manifest.format_version -ge 4) {
        $costQuery = "select json_build_object('spend_logs', (select count(*) from `"LiteLLM_SpendLogs`"), 'spend_success_total_usd', (select round(coalesce(sum(spend),0)::numeric,6)::text from `"LiteLLM_SpendLogs`" where status='success'), 'budget_settings_version', (select version from ctc_budget.settings where id=1), 'budget_limits', (select count(*) from ctc_budget.limits), 'budget_audit_log', (select count(*) from ctc_budget.audit_log), 'budget_blocked_requests', (select count(*) from ctc_budget.blocked_requests), 'budget_reservations', (select count(*) from ctc_budget.reservations))"
        $restoredCosts = (& docker exec $scratchContainer psql -U restore_user -d restore_db -Atc $costQuery) | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw "Could not validate restored cost and budget data." }
        foreach ($field in @("spend_logs", "spend_success_total_usd", "budget_settings_version", "budget_limits", "budget_audit_log", "budget_blocked_requests", "budget_reservations")) {
            if ("$($restoredCosts.$field)" -ne "$($manifest.data.costs.$field)") {
                throw "Restored $field ($($restoredCosts.$field)) differs from the backup manifest ($($manifest.data.costs.$field))."
            }
        }
        if ($scanInput) {
            $dumpHits = $scanInput | docker exec -i $scratchContainer sh -c 'pg_restore -f /tmp/drill-plain.sql /tmp/litellm.dump && grep -c -F -f /dev/stdin /tmp/drill-plain.sql; rm -f /tmp/drill-plain.sql'
            if ([int64]("$dumpHits".Trim()) -ne 0) { throw "The PostgreSQL dump contains current service secret values ($dumpHits line(s))." }
            Write-Output "Secret scan: PostgreSQL dump (expanded to SQL) contains no current service secret value."
        }
        Write-Output "Cost data verified: spend_logs=$($restoredCosts.spend_logs), spend_total_usd=$($restoredCosts.spend_success_total_usd), budget_limits=$($restoredCosts.budget_limits), audit_entries=$($restoredCosts.budget_audit_log)"

        if (-not $SkipApplicationCheck) {
            Write-Output "Starting the restored application on an isolated internal network..."
            & docker network create --internal $scratchNetwork | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not create the isolated drill network." }
            & docker network connect --alias postgres $scratchNetwork $scratchContainer
            if ($LASTEXITCODE -ne 0) { throw "Could not attach scratch PostgreSQL to the drill network." }
            & docker run -d --name $scratchRedisContainer --restart=no --network $scratchNetwork --network-alias redis `
                redis@sha256:bb186d083732f669da90be8b0f975a37812b15e913465bb14d845db72a4e3e08 redis-server --save "" --appendonly no | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not start scratch Redis." }
            $drillSecret = New-SecureToken
            & docker run -d --name $scratchWebUIContainer --restart=no --network $scratchNetwork --network-alias open-webui `
                --mount "type=volume,source=$scratchOpenWebUIVolume,target=/app/backend/data" `
                --mount "type=bind,source=$openWebUIPath,target=/backup,readonly" `
                --mount "type=bind,source=$(Join-Path $PSScriptRoot 'restore-drill'),target=/drill,readonly" `
                -e "WEBUI_SECRET_KEY=$drillSecret" -e "ENABLE_OLLAMA_API=false" -e "ENABLE_SIGNUP=false" `
                -e "HF_HUB_OFFLINE=1" -e "RAG_EMBEDDING_MODEL_AUTO_UPDATE=false" -e "ENABLE_FORWARD_USER_INFO_HEADERS=true" `
                $openWebUIImage | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not start the restored Open WebUI." }
            & docker run -d --name $scratchAdminApiContainer --restart=no --network $scratchNetwork --network-alias admin-api `
                --mount "type=volume,source=$scratchCollaborationVolume,target=/data/collaboration-files" `
                -e "POSTGRES_HOST=postgres" -e "POSTGRES_PORT=5432" -e "POSTGRES_DB=restore_db" -e "POSTGRES_USER=restore_user" `
                -e "POSTGRES_PASSWORD=$scratchPassword" -e "OPENWEBUI_BASE_URL=http://open-webui:8080" -e "REDIS_URL=redis://redis:6379/0" `
                -e "AI_ROUTER_BASE_URL=http://unavailable.invalid/v1" -e "CTC_INTERNAL_API_KEY=$drillSecret" `
                -e "COLLABORATION_FILES_PATH=/data/collaboration-files" `
                ctc-arch/admin-api:1.0 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not start the restored Admin API." }

            $expected = [ordered]@{
                users = [int64]$manifest.data.openwebui.users
                spend_success_total_usd = $manifest.data.costs.spend_success_total_usd
                budget_audit_log = [int64]$manifest.data.costs.budget_audit_log
                budget_settings_version = [int64]$manifest.data.costs.budget_settings_version
            } | ConvertTo-Json -Compress
            $applicationResult = & docker exec -w /app/backend -e "DRILL_EXPECTED=$expected" $scratchWebUIContainer python /drill/validate_openwebui.py
            $applicationExit = $LASTEXITCODE
            Write-Output "Application validation: $applicationResult"
            if ($applicationExit -ne 0) { throw "The restored application failed usability validation." }
        }
    }

    Write-Output "Restore drill passed: users=$($sqlite.users), chats=$($sqlite.chats), settings=$($sqlite.settings), spend_logs=$restoredSpendCount, collaboration_projects=$restoredProjectCount, collaboration_messages=$restoredMessageCount"
} finally {
    foreach ($drillContainer in @($scratchWebUIContainer, $scratchAdminApiContainer, $scratchRedisContainer)) {
        if ($drillContainer -match '^ctc-stage4-restore-(webui|adminapi|redis)-') {
            & docker rm -f $drillContainer 2>$null | Out-Null
        }
    }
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
    if ($scratchNetwork -match '^ctc-stage4-restore-net-') {
        & docker network rm $scratchNetwork 2>$null | Out-Null
    }
}
