"""Application-level restore validation, run INSIDE the isolated restored Open WebUI container.

The drill container uses a throwaway WEBUI_SECRET_KEY, so tokens minted here are
valid only against this isolated instance (never against production). Nothing
secret is printed; the output is a JSON summary.

Checks, through the real HTTP API of the restored application:
  * every chat is readable by its owner,
  * every file record downloads for its owner with the exact SHA-256 recorded at backup time,
  * ownership survived the restore (another user gets 404 for a file),
  * the admin user list matches the backup,
  * the restored Admin API reports the same spend total, budget limits and audit log.
"""
import hashlib
import json
import os
import sqlite3
import sys
import time
from datetime import timedelta

import requests

BASE = "http://127.0.0.1:8080"
ADMIN_API = os.environ.get("DRILL_ADMIN_API", "http://admin-api:5000")
expected = json.loads(os.environ["DRILL_EXPECTED"])
inventory = json.load(open("/backup/uploads-inventory.json"))

for _ in range(120):
    try:
        if requests.get(f"{BASE}/health", timeout=3).status_code == 200:
            break
    except requests.RequestException:
        pass
    time.sleep(2)

sys.path.insert(0, "/app/backend")  # the Open WebUI package lives here, not next to this script
from open_webui.utils.auth import create_token  # noqa: E402  (after the server is up)

database = sqlite3.connect("file:/app/backend/data/webui.db?mode=ro", uri=True)
users = database.execute("select id, role from user").fetchall()
chats = database.execute("select id, user_id from chat").fetchall()
files = database.execute("select id, user_id, path from file").fetchall()
database.close()

tokens = {}


def token(user_id):
    if user_id not in tokens:
        tokens[user_id] = create_token({"id": user_id}, expires_delta=timedelta(minutes=10))
    return {"Authorization": f"Bearer {tokens[user_id]}"}


failures, summary = [], {}

readable = 0
for chat_id, owner in chats:
    response = requests.get(f"{BASE}/api/v1/chats/{chat_id}", headers=token(owner), timeout=30)
    if response.status_code == 200 and response.json().get("id") == chat_id:
        readable += 1
    else:
        failures.append(f"chat {chat_id} status {response.status_code}")
summary["chats_readable_by_owner"] = f"{readable}/{len(chats)}"

matched = 0
prefix = "/app/backend/data/"
for file_id, owner, path in files:
    relative = (path or "")[len(prefix):]
    want = inventory["files"].get(relative, {}).get("sha256")
    response = requests.get(f"{BASE}/api/v1/files/{file_id}/content", headers=token(owner), timeout=60)
    got = hashlib.sha256(response.content).hexdigest() if response.status_code == 200 else None
    if want and got == want:
        matched += 1
    else:
        failures.append(f"file {file_id} status {response.status_code} checksum_match={got == want}")
summary["files_downloaded_with_matching_sha256"] = f"{matched}/{len(files)}"

if files and len(users) > 1:
    file_id, owner, _ = files[0]
    stranger = next((uid for uid, role in users if uid != owner and role != "admin"), None)
    if stranger:
        status = requests.get(f"{BASE}/api/v1/files/{file_id}/content", headers=token(stranger), timeout=30).status_code
        summary["ownership_preserved_other_user_status"] = status
        if status not in (401, 403, 404):
            failures.append(f"restored file readable by another user: {status}")

admin_id = next((uid for uid, role in users if role == "admin"), None)
if not admin_id:
    failures.append("no admin user in restored data")
else:
    listed = requests.get(f"{BASE}/api/v1/users/all", headers=token(admin_id), timeout=30)
    count = len(listed.json().get("users", [])) if listed.status_code == 200 else None
    summary["users_listed_by_admin"] = count
    if count != expected["users"]:
        failures.append(f"user list {count} != backup {expected['users']}")

    for _ in range(60):
        try:
            if requests.get(f"{ADMIN_API}/", timeout=3).status_code == 200:
                break
        except requests.RequestException:
            pass
        time.sleep(2)
    usage = requests.get(f"{ADMIN_API}/admin/model-usage", headers=token(admin_id), timeout=60)
    if usage.status_code != 200:
        failures.append(f"admin-api model-usage status {usage.status_code}")
    else:
        total = round(usage.json()["totals"]["cost"], 6)
        summary["admin_api_total_spend_usd"] = total
        if abs(total - float(expected["spend_success_total_usd"])) > 0.000002:
            failures.append(f"spend total {total} != backup {expected['spend_success_total_usd']}")
    audit = requests.get(f"{ADMIN_API}/admin/costs/audit?limit=500", headers=token(admin_id), timeout=30)
    overview = requests.get(f"{ADMIN_API}/admin/costs/overview", headers=token(admin_id), timeout=60)
    if audit.status_code != 200 or overview.status_code != 200:
        failures.append(f"admin-api costs status audit={audit.status_code} overview={overview.status_code}")
    else:
        summary["admin_api_audit_entries"] = len(audit.json())
        summary["admin_api_costs_overview"] = "ok"
        summary["admin_api_budget_settings_version"] = overview.json()["settings"]["version"]
        if len(audit.json()) != expected["budget_audit_log"]:
            failures.append(f"audit entries {len(audit.json())} != backup {expected['budget_audit_log']}")
        if overview.json()["settings"]["version"] != expected["budget_settings_version"]:
            failures.append("budget settings version differs from backup")

summary["failures"] = failures
print(json.dumps(summary))
sys.exit(1 if failures else 0)
