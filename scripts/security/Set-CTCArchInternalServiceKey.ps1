<#
.SYNOPSIS
  Create or rotate CTC_INTERNAL_API_KEY, the service-to-service secret.

.DESCRIPTION
  CTC_INTERNAL_API_KEY authenticates trusted CTC ARCH services (Open WebUI,
  artifact-service, collaboration worker) to the AI Router and Open WebUI to
  the artifact service. The LiteLLM master key is then held only by LiteLLM
  and the AI Router, so no other service can reach a paid provider without
  passing Router V2 and budget enforcement.

  Open WebUI persists its connection keys in its own database, so this script
  also updates the two persisted settings that point at the AI Router:
    openai.api_keys (the ai-router connection)
    image_generation.openai.api_key
  Fingerprints of the previous values are written to a file inside the backups/ folder
  (git-ignored) as SHA-256 fingerprints only. No secret is printed or stored.

.PARAMETER Rotate
  Replace an existing CTC_INTERNAL_API_KEY. Without it, an existing key is reused.

.PARAMETER NoRecreate
  Only update .env and Open WebUI settings; do not recreate containers.
#>
param(
    [switch]$Rotate,
    [switch]$NoRecreate
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$envPath = Join-Path $projectRoot ".env"
$composeFile = Join-Path $projectRoot "docker-compose.yml"
$routerUrl = "http://ai-router:8000/v1"

function New-SecureToken([int]$byteCount) {
    $bytes = New-Object byte[] $byteCount
    [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
}

if (-not (Test-Path -LiteralPath $envPath)) { throw ".env was not found at $envPath" }
$lines = [IO.File]::ReadAllLines($envPath)
$existing = $lines | Where-Object { $_ -match '^CTC_INTERNAL_API_KEY=.+' } | Select-Object -First 1
$masterLine = $lines | Where-Object { $_ -match '^LITELLM_MASTER_KEY=.+' } | Select-Object -First 1
if (-not $masterLine) { throw "LITELLM_MASTER_KEY is missing from .env" }

if ($existing -and -not $Rotate) {
    $key = $existing.Substring($existing.IndexOf("=") + 1)
    Write-Output "Reusing the existing CTC_INTERNAL_API_KEY."
} else {
    $key = New-SecureToken 48
    if ($key -eq $masterLine.Substring($masterLine.IndexOf("=") + 1)) { throw "Generated key collides with the master key" }
}

$openWebUIRunning = (docker ps --filter "name=^open-webui$" --format "{{.Names}}") -eq "open-webui"
if ($openWebUIRunning) {
    $backupDir = Join-Path $projectRoot ("backups\" + (Get-Date -Format "yyyy-MM-dd_HHmmss") + "_openwebui-connection-keys")
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $program = @'
import json, os, sqlite3, sys, time

database_path = "/app/backend/data/webui.db"
router_url = os.environ["CTC_ROUTER_URL"]
new_key = os.environ["CTC_NEW_KEY"]
connection = sqlite3.connect(database_path, timeout=10)
try:
    rows = dict(connection.execute(
        "SELECT key, value FROM config WHERE key IN ('openai.api_base_urls','openai.api_keys',"
        "'image_generation.openai.api_base_url','image_generation.openai.api_key')"
    ).fetchall())
    # Only fingerprints of the previous values are reported (never the values).
    import hashlib
    sys.stdout.write(json.dumps({key: hashlib.sha256(value.encode()).hexdigest()[:16] for key, value in rows.items()}))
    urls = json.loads(rows.get("openai.api_base_urls", "[]"))
    if router_url not in urls:
        raise RuntimeError("The AI Router connection was not found in Open WebUI")
    keys = json.loads(rows.get("openai.api_keys", "[]"))
    keys = list(keys) if isinstance(keys, list) else []
    keys.extend([""] * (len(urls) - len(keys)))
    keys = keys[:len(urls)]
    keys[urls.index(router_url)] = new_key
    now = int(time.time())
    with connection:
        connection.execute("UPDATE config SET value=?, updated_at=? WHERE key='openai.api_keys'", (json.dumps(keys), now))
        image_url = json.loads(rows.get("image_generation.openai.api_base_url", "null"))
        if image_url == router_url and "image_generation.openai.api_key" in rows:
            connection.execute("UPDATE config SET value=?, updated_at=? WHERE key='image_generation.openai.api_key'",
                               (json.dumps(new_key), now))
finally:
    connection.close()
'@
    $previous = $program | docker exec -i -e "CTC_NEW_KEY=$key" -e "CTC_ROUTER_URL=$routerUrl" open-webui python -
    if ($LASTEXITCODE -ne 0) { throw "Failed to update Open WebUI connection keys (nothing else was changed)." }
    [IO.File]::WriteAllText((Join-Path $backupDir "previous-openwebui-connection-fingerprints.json"), $previous)
    Write-Output "Open WebUI router connection keys updated (fingerprints of previous values saved under backups/)."
} else {
    Write-Output "open-webui is not running: a new Open WebUI volume will take the key from the environment."
}

if (-not $existing -or $Rotate) {
    $newLines = [Collections.Generic.List[string]]::new()
    $written = $false
    foreach ($line in $lines) {
        if ($line -match '^CTC_INTERNAL_API_KEY=') { $newLines.Add("CTC_INTERNAL_API_KEY=$key"); $written = $true }
        else { $newLines.Add($line) }
    }
    if (-not $written) { $newLines.Add("CTC_INTERNAL_API_KEY=$key") }
    $staged = "$envPath.internal-key-new"
    [IO.File]::WriteAllLines($staged, $newLines, (New-Object Text.UTF8Encoding($false)))
    [IO.File]::Move($staged, $envPath, $true)
    Write-Output "CTC_INTERNAL_API_KEY written to .env."
}

if (-not $NoRecreate) {
    docker compose -f $composeFile up -d --no-build --force-recreate ai-router artifact-service admin-api collaboration-worker open-webui
    if ($LASTEXITCODE -ne 0) { throw "Failed to recreate services with the internal service key." }
}
Write-Output "Done. No secret values were printed."
