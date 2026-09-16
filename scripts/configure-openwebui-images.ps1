$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $projectRoot ".env"
$keyLine = Get-Content -LiteralPath $envPath |
    Where-Object { $_ -match '^LITELLM_MASTER_KEY=' } |
    Select-Object -First 1

if (-not $keyLine) {
    throw "LITELLM_MASTER_KEY was not found in .env"
}

$internalKey = $keyLine.Substring($keyLine.IndexOf("=") + 1).Trim('"').Trim("'")
if (-not $internalKey) {
    throw "LITELLM_MASTER_KEY is empty"
}

if (-not (docker inspect open-webui 2>$null)) {
    throw "The open-webui container is not available. Start the Compose stack first."
}

# Open WebUI persists image settings in its existing SQLite volume. Upsert only
# the image-generation keys needed by CTC-ARCH; no provider credential is stored.
$migration = @'
import json
import os
import sqlite3
import time

database_path = "/app/backend/data/webui.db"
settings = {
    "image_generation.enable": True,
    "image_generation.engine": "openai",
    "image_generation.model": "gpt-image-1.5",
    "image_generation.size": "auto",
    "image_generation.prompt.enable": False,
    "image_generation.openai.api_base_url": "http://ai-router:8000/v1",
    "image_generation.openai.api_version": "",
    "image_generation.openai.api_key": os.environ["CTC_IMAGE_API_KEY"],
    "image_generation.openai.params": {},
}

connection = sqlite3.connect(database_path, timeout=10)
try:
    with connection:
        for key, value in settings.items():
            connection.execute(
                """
                INSERT INTO config (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), int(time.time())),
            )
finally:
    connection.close()

print("Open WebUI image generation now uses the internal CTC-ARCH image route.")
'@

$migration | docker exec -i `
    -e "CTC_IMAGE_API_KEY=$internalKey" `
    open-webui python -

$internalKey = $null
if ($LASTEXITCODE -ne 0) {
    throw "Open WebUI image configuration failed."
}

docker compose -f (Join-Path $projectRoot "docker-compose.yml") restart open-webui
if ($LASTEXITCODE -ne 0) {
    throw "Open WebUI was configured, but restarting it failed."
}

Write-Output "Open WebUI restarted with image generation enabled."
