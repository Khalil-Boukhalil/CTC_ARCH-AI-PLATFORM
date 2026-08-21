$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $projectRoot ".env"
$stagedEnvPath = Join-Path $projectRoot ".env.stage1-new"

function New-SecureToken([int]$byteCount, [string]$prefix = "") {
    $bytes = New-Object byte[] $byteCount
    [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    $token = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    return "$prefix$token"
}

function Set-OpenWebUIRouterKey([string]$key) {
    @'
import json
import os
import sqlite3
import time

database_path = "/app/backend/data/webui.db"
router_url = "http://ai-router:8000/v1"
new_key = os.environ["CTC_ROUTER_KEY"]

connection = sqlite3.connect(database_path, timeout=10)
try:
    urls_row = connection.execute(
        "SELECT value FROM config WHERE key = 'openai.api_base_urls'"
    ).fetchone()
    keys_row = connection.execute(
        "SELECT value FROM config WHERE key = 'openai.api_keys'"
    ).fetchone()
    if not urls_row or not keys_row:
        raise RuntimeError("Open WebUI OpenAI connection configuration is missing")

    urls = json.loads(urls_row[0])
    keys = json.loads(keys_row[0])
    if router_url not in urls:
        raise RuntimeError("The CTC-ARCH router connection was not found")
    keys = list(keys) if isinstance(keys, list) else []
    keys.extend([""] * (len(urls) - len(keys)))
    keys = keys[:len(urls)]
    keys[urls.index(router_url)] = new_key

    with connection:
        connection.execute(
            "UPDATE config SET value = ?, updated_at = ? WHERE key = 'openai.api_keys'",
            (json.dumps(keys), int(time.time())),
        )
finally:
    connection.close()
'@ | docker exec -i -e "CTC_ROUTER_KEY=$key" open-webui python -
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to update the Open WebUI router credential."
    }
}

$lines = [IO.File]::ReadAllLines($envPath)
$values = @{}
foreach ($line in $lines) {
    if ($line -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
        $values[$Matches[1]] = $Matches[2]
    }
}

foreach ($required in @("POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD", "LITELLM_MASTER_KEY")) {
    if (-not $values.ContainsKey($required)) {
        throw "Missing $required in .env"
    }
}
if ($values["POSTGRES_USER"] -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
    throw "POSTGRES_USER contains unsupported characters"
}

$oldPostgresPassword = $values["POSTGRES_PASSWORD"]
$oldLiteLLMKey = $values["LITELLM_MASTER_KEY"]
$newPostgresPassword = New-SecureToken 32
$newLiteLLMKey = New-SecureToken 32 "sk-"

$newLines = foreach ($line in $lines) {
    if ($line -match '^POSTGRES_PASSWORD=') {
        "POSTGRES_PASSWORD=$newPostgresPassword"
    } elseif ($line -match '^LITELLM_MASTER_KEY=') {
        "LITELLM_MASTER_KEY=$newLiteLLMKey"
    } else {
        $line
    }
}

try {
    [IO.File]::WriteAllLines($stagedEnvPath, $newLines, (New-Object Text.UTF8Encoding($false)))

    $alterSql = "ALTER ROLE `"$($values['POSTGRES_USER'])`" WITH PASSWORD '$newPostgresPassword';"
    $alterSql | docker exec -i ctc-postgres psql -v ON_ERROR_STOP=1 -U $values["POSTGRES_USER"] -d $values["POSTGRES_DB"]
    if ($LASTEXITCODE -ne 0) {
        throw "PostgreSQL rejected the password rotation."
    }

    Set-OpenWebUIRouterKey $newLiteLLMKey
    [IO.File]::Move($stagedEnvPath, $envPath, $true)
} catch {
    $rollbackSql = "ALTER ROLE `"$($values['POSTGRES_USER'])`" WITH PASSWORD '$oldPostgresPassword';"
    $rollbackSql | docker exec -i ctc-postgres psql -v ON_ERROR_STOP=1 -U $values["POSTGRES_USER"] -d $values["POSTGRES_DB"] | Out-Null
    Set-OpenWebUIRouterKey $oldLiteLLMKey
    if (Test-Path -LiteralPath $stagedEnvPath) {
        [IO.File]::Delete($stagedEnvPath)
    }
    throw
}

docker compose -f (Join-Path $projectRoot "docker-compose.yml") up -d --no-build --force-recreate postgres
if ($LASTEXITCODE -ne 0) { throw "Failed to recreate PostgreSQL after rotation." }

docker compose -f (Join-Path $projectRoot "docker-compose.yml") up -d --no-build --force-recreate litellm admin-api open-webui
if ($LASTEXITCODE -ne 0) { throw "Failed to recreate dependent services after rotation." }

Write-Output "Credential rotation completed without printing secret values."
