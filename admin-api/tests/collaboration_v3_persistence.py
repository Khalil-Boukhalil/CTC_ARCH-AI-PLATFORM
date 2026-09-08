"""Two-phase restart persistence check for V3 PostgreSQL and file-volume state."""
import json, sys
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collaboration, main
from auth import require_authenticated_user

STATE = Path("/data/collaboration-files/.v3-persistence-state.json")
USERS = {
    "owner": {"id": "persist-owner", "name": "Persist Owner", "email": "persist-owner@example.invalid", "role": "user"},
    "editor": {"id": "persist-editor", "name": "Persist Sarah", "email": "persist-editor@example.invalid", "role": "user"},
}

def fake_user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if token not in USERS: raise HTTPException(401, "bad token")
    return USERS[token]

def h(token): return {"Authorization": f"Bearer {token}"}

def client():
    main.app.dependency_overrides[require_authenticated_user] = fake_user
    collaboration.authenticate_token = lambda token: USERS[token]
    return TestClient(main.app)

def setup():
    c = client(); project = c.post("/collaboration/projects", headers=h("owner"), json={"name": "Persistence Test"}).json(); pid = project["id"]
    c.post(f"/collaboration/projects/{pid}/members", headers=h("owner"), json={"email": USERS["editor"]["email"], "display_name": USERS["editor"]["name"], "role": "editor"})
    c.get(f"/collaboration/projects/{pid}", headers=h("editor"))
    chat = c.post(f"/collaboration/projects/{pid}/chats", headers=h("owner"), json={"title": "Persistent"}).json()
    message = c.post(f"/collaboration/chats/{chat['id']}/messages", headers=h("owner"), json={"content": "@Persist verify restart", "generate_ai": False}).json()["message"]
    c.put(f"/collaboration/messages/{message['id']}/reactions/%E2%9C%85", headers=h("editor"))
    file = c.post(f"/collaboration/projects/{pid}/files", headers=h("owner"), files={"upload": ("persistent.txt", b"survives restart", "text/plain")}).json()
    STATE.write_text(json.dumps({"project": pid, "message": message["id"], "file": file["id"]}))
    print("PASS persistence setup")

def verify():
    c = client(); state = json.loads(STATE.read_text())
    assert c.get(f"/collaboration/messages/{state['message']}/reactions", headers=h("owner")).json()[0]["emoji"] == "✅"
    assert any(item["kind"] == "project_added" for item in c.get("/collaboration/notifications", headers=h("editor")).json())
    assert c.get(f"/collaboration/files/{state['file']}", headers=h("editor")).content == b"survives restart"
    c.delete(f"/collaboration/files/{state['file']}", headers=h("owner")); STATE.unlink(missing_ok=True)
    with collaboration._connection() as connection, connection.cursor() as cursor: cursor.execute("DELETE FROM ctc_collab.projects WHERE id=%s", (state["project"],))
    print("PASS restart persistence: notification, reaction, metadata and private file survived")

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"setup", "verify"}: raise SystemExit("setup|verify")
    {"setup": setup, "verify": verify}[sys.argv[1]]()
