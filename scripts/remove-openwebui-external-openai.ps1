$ErrorActionPreference = "Stop"

$migration = @'
import json
import sqlite3
import time
import uuid

database_path = "/app/backend/data/webui.db"
router_url = "http://ai-router:8000/v1"

connection = sqlite3.connect(database_path, timeout=10)
try:
    values = {}
    for key in ("openai.api_base_urls", "openai.api_keys", "openai.api_configs"):
        row = connection.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
        if not row:
            raise RuntimeError(f"Missing Open WebUI setting: {key}")
        values[key] = json.loads(row[0])

    urls = values["openai.api_base_urls"]
    keys = values["openai.api_keys"]
    configs = values["openai.api_configs"]
    if router_url not in urls:
        raise RuntimeError("The CTC-ARCH router connection was not found")

    router_index = urls.index(router_url)
    router_key = keys[router_index] if router_index < len(keys) else ""
    router_config = configs.get(str(router_index), {})
    router_config.update({
        "enable": True,
        "model_ids": ["ctc-arch-auto"],
        "connection_type": "local",
        "auth_type": "bearer",
    })

    secured_values = {
        "openai.enable": True,
        "openai.api_base_urls": [router_url],
        "openai.api_keys": [router_key],
        "openai.api_configs": {"0": router_config},
    }
    with connection:
        for key, value in secured_values.items():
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

        # Open WebUI applies model-level access control after discovering the
        # connection. Grant all signed-in employees read access to Auto only,
        # and remove stale wildcard grants for directly exposed model records.
        auto_model = connection.execute(
            "SELECT 1 FROM model WHERE id = ?", ("ctc-arch-auto",)
        ).fetchone()
        if not auto_model:
            raise RuntimeError("The ctc-arch-auto Open WebUI model record was not found")

        connection.execute(
            """
            DELETE FROM access_grant
            WHERE resource_type = 'model'
              AND principal_type = 'user'
              AND principal_id = '*'
              AND resource_id <> 'ctc-arch-auto'
            """
        )
        existing_grant = connection.execute(
            """
            SELECT 1 FROM access_grant
            WHERE resource_type = 'model'
              AND resource_id = 'ctc-arch-auto'
              AND principal_type = 'user'
              AND principal_id = '*'
              AND permission = 'read'
            """
        ).fetchone()
        if not existing_grant:
            connection.execute(
                """
                INSERT INTO access_grant
                    (id, resource_type, resource_id, principal_type,
                     principal_id, permission, created_at)
                VALUES (?, 'model', 'ctc-arch-auto', 'user', '*', 'read', ?)
                """,
                (str(uuid.uuid4()), int(time.time())),
            )
finally:
    connection.close()

print("Open WebUI now has only the internal CTC-ARCH router connection.")
'@

$migration | docker exec -i open-webui python -
if ($LASTEXITCODE -ne 0) {
    throw "Failed to remove the external OpenAI connection."
}

docker compose up -d --no-deps --force-recreate open-webui
if ($LASTEXITCODE -ne 0) {
    throw "Open WebUI was configured, but recreating it failed."
}

Write-Output "Open WebUI recreated with the local-only pilot connection."
