$ErrorActionPreference = "Stop"

$container = "open-webui"
$oldBaseUrl = "http://litellm:4000/v1"
$newBaseUrl = "http://ai-router:8000/v1"
$publicModel = "ctc-arch-auto"

if (-not (docker inspect $container 2>$null)) {
    throw "The $container container is not available. Start the Compose stack first."
}

# Open WebUI v0.11 stores provider configuration in its persistent SQLite DB.
# This changes only the existing CTC/LiteLLM connection URL and advertised model.
$migration = @'
import json
import os
import sqlite3

database_path = "/app/backend/data/webui.db"
old_url = os.environ["CTC_OLD_URL"]
new_url = os.environ["CTC_NEW_URL"]
public_model = os.environ["CTC_PUBLIC_MODEL"]

connection = sqlite3.connect(database_path, timeout=10)
try:
    urls_row = connection.execute(
        "SELECT value FROM config WHERE key = 'openai.api_base_urls'"
    ).fetchone()
    configs_row = connection.execute(
        "SELECT value FROM config WHERE key = 'openai.api_configs'"
    ).fetchone()
    if not urls_row or not configs_row:
        raise RuntimeError("Open WebUI OpenAI connection settings were not found")

    urls = json.loads(urls_row[0])
    configs = json.loads(configs_row[0])
    if new_url in urls:
        index = urls.index(new_url)
    elif old_url in urls:
        index = urls.index(old_url)
        urls[index] = new_url
    else:
        raise RuntimeError(f"Expected CTC connection {old_url!r} was not found")

    config = configs.setdefault(str(index), {})
    config["enable"] = True
    config["model_ids"] = [public_model]

    with connection:
        connection.execute(
            "UPDATE config SET value = ? WHERE key = 'openai.api_base_urls'",
            (json.dumps(urls),),
        )
        connection.execute(
            "UPDATE config SET value = ? WHERE key = 'openai.api_configs'",
            (json.dumps(configs),),
        )
finally:
    connection.close()

print(f"Open WebUI CTC connection now uses {new_url} and model {public_model}.")
'@

$migration | docker exec -i `
    -e "CTC_OLD_URL=$oldBaseUrl" `
    -e "CTC_NEW_URL=$newBaseUrl" `
    -e "CTC_PUBLIC_MODEL=$publicModel" `
    $container python -

if ($LASTEXITCODE -ne 0) {
    throw "Open WebUI router configuration failed."
}

docker compose restart open-webui
if ($LASTEXITCODE -ne 0) {
    throw "Open WebUI was configured, but restarting it failed."
}

Write-Output "Open WebUI restarted. Refresh the browser and select CTC-ARCH Auto."
