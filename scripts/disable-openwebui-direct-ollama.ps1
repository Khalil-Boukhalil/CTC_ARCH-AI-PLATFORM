$ErrorActionPreference = "Stop"

$migration = @'
import json
import sqlite3
import time

database_path = "/app/backend/data/webui.db"
settings = {
    "ollama.enable": False,
    "ollama.base_urls": [],
    "ollama.api_configs": {},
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

print("Open WebUI direct Ollama access is disabled.")
'@

$migration | docker exec -i open-webui python -
if ($LASTEXITCODE -ne 0) {
    throw "Failed to disable the persistent Open WebUI Ollama connector."
}

docker compose up -d --no-deps --force-recreate open-webui
if ($LASTEXITCODE -ne 0) {
    throw "Open WebUI was configured, but recreating it failed."
}

Write-Output "Open WebUI recreated with direct Ollama disabled."
