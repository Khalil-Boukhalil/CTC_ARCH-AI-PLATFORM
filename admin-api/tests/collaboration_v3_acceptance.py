"""Live Collaboration V3 feature, security and persistence acceptance checks."""

import sys
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collaboration
import main
from auth import require_admin_user, require_authenticated_user

USERS = {
    "owner": {"id": "v3-owner", "name": "Alice Owner", "email": "v3-owner@example.invalid", "role": "admin"},
    "editor": {"id": "v3-editor", "name": "Sarah Editor", "email": "v3-editor@example.invalid", "role": "user"},
    "viewer": {"id": "v3-viewer", "name": "Victor Viewer", "email": "v3-viewer@example.invalid", "role": "user"},
    "outsider": {"id": "v3-outsider", "name": "Oscar Outsider", "email": "v3-outsider@example.invalid", "role": "user"},
}


def fake_user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if token not in USERS: raise HTTPException(401, "invalid test token")
    return USERS[token]


def headers(user): return {"Authorization": f"Bearer {user}"}


def receive_type(socket, expected, attempts=20):
    for _ in range(attempts):
        event = socket.receive_json()
        if event.get("type") == expected: return event
    raise AssertionError(f"Did not receive {expected}")


def run():
    main.app.dependency_overrides[require_authenticated_user] = fake_user
    main.app.dependency_overrides[require_admin_user] = fake_user
    original_auth = collaboration.authenticate_token; collaboration.authenticate_token = lambda token: USERS[token]
    client = TestClient(main.app); project_id = file_id = None
    try:
        created = client.post("/collaboration/projects", headers=headers("owner"), json={"name": "V3 Acceptance"})
        assert created.status_code == 201, created.text
        project_id = created.json()["id"]
        for user, role in (("editor", "editor"), ("viewer", "viewer")):
            assert client.post(f"/collaboration/projects/{project_id}/members", headers=headers("owner"), json={
                "email": USERS[user]["email"], "display_name": USERS[user]["name"], "role": role,
            }).status_code == 201
        # Resolve invited identities, which also proves separate Open WebUI accounts work.
        assert client.get(f"/collaboration/projects/{project_id}", headers=headers("editor")).status_code == 200
        assert client.get(f"/collaboration/projects/{project_id}", headers=headers("viewer")).status_code == 200
        chat = client.post(f"/collaboration/projects/{project_id}/chats", headers=headers("editor"), json={"title": "V3 Chat"}).json()
        chat_id = chat["id"]

        mentioned = client.post(f"/collaboration/chats/{chat_id}/messages", headers=headers("owner"), json={
            "content": "@Sarah please review. @Oscar is not a project member.", "generate_ai": False,
        })
        assert mentioned.status_code == 201, mentioned.text
        message_id = mentioned.json()["message"]["id"]
        assert mentioned.json()["mentions"] == [USERS["editor"]["email"]]
        editor_notifications = client.get("/collaboration/notifications", headers=headers("editor")).json()
        mention_notification = next(item for item in editor_notifications if item["kind"] == "mention")
        assert mention_notification["message_id"] == message_id and mention_notification["read_at"] is None
        assert not any(item["recipient_email"] == USERS["outsider"]["email"] for item in editor_notifications)
        assert client.post(f"/collaboration/notifications/{mention_notification['id']}/read", headers=headers("outsider")).status_code == 404
        assert client.post(f"/collaboration/notifications/{mention_notification['id']}/read", headers=headers("editor")).status_code == 200

        unread = client.get("/collaboration/unread", headers=headers("editor")).json()
        assert unread["chats"][chat_id] == 1
        client.post(f"/collaboration/chats/{chat_id}/read", headers=headers("editor"))
        assert client.get("/collaboration/unread", headers=headers("editor")).json()["chats"][chat_id] == 0

        with client.websocket_connect("/collaboration/ws") as observer:
            observer.send_json({"type": "authenticate", "token": "editor"}); receive_type(observer, "authenticated")
            observer.send_json({"type": "join_chat", "chat_id": chat_id}); receive_type(observer, "joined")
            reaction = client.put(f"/collaboration/messages/{message_id}/reactions/%E2%9D%A4%EF%B8%8F", headers=headers("viewer"))
            assert reaction.status_code == 200, reaction.text
            assert receive_type(observer, "reaction.changed")["message_id"] == message_id
        reactions = client.get(f"/collaboration/messages/{message_id}/reactions", headers=headers("owner")).json()
        assert len(reactions) == 1
        client.put(f"/collaboration/messages/{message_id}/reactions/%E2%9D%A4%EF%B8%8F", headers=headers("viewer"))
        assert len(client.get(f"/collaboration/messages/{message_id}/reactions", headers=headers("owner")).json()) == 1

        uploaded = client.post(f"/collaboration/projects/{project_id}/files", headers=headers("editor"), files={
            "upload": ("estimate.txt", b"confidential estimate", "text/plain")
        })
        assert uploaded.status_code == 201, uploaded.text
        file_id = uploaded.json()["id"]
        download = client.get(f"/collaboration/files/{file_id}", headers=headers("viewer"))
        assert download.status_code == 200 and download.content == b"confidential estimate"
        assert client.get(f"/collaboration/files/{file_id}", headers=headers("outsider")).status_code == 403
        assert client.post(f"/collaboration/projects/{project_id}/files", headers=headers("viewer"), files={"upload": ("x.txt", b"x")}).status_code == 403

        members = client.get(f"/collaboration/projects/{project_id}", headers=headers("owner")).json()["members"]
        viewer_member = next(item for item in members if item["email"] == USERS["viewer"]["email"])
        role_body = {"role": "editor", "expected_version": viewer_member["version"]}
        assert client.patch(f"/collaboration/projects/{project_id}/members/{USERS['viewer']['email']}", headers=headers("outsider"), json=role_body).status_code == 403
        changed_role = client.patch(f"/collaboration/projects/{project_id}/members/{USERS['viewer']['email']}", headers=headers("owner"), json=role_body)
        assert changed_role.status_code == 200
        assert client.patch(f"/collaboration/projects/{project_id}/members/{USERS['viewer']['email']}", headers=headers("owner"), json=role_body).status_code == 409
        assert client.patch(f"/collaboration/projects/{project_id}/members/{USERS['viewer']['email']}", headers=headers("owner"), json={"role": "viewer", "expected_version": changed_role.json()["version"]}).status_code == 200
        assert any(item["kind"] == "role_changed" for item in client.get("/collaboration/notifications", headers=headers("viewer")).json())

        project = client.get(f"/collaboration/projects/{project_id}", headers=headers("owner")).json()
        renamed = client.patch(f"/collaboration/projects/{project_id}", headers=headers("owner"), json={"name": "Renamed V3", "expected_version": project["version"]})
        assert renamed.status_code == 200
        stale = client.patch(f"/collaboration/projects/{project_id}", headers=headers("owner"), json={"name": "Stale overwrite", "expected_version": project["version"]})
        assert stale.status_code == 409
        current = client.get(f"/collaboration/projects/{project_id}", headers=headers("owner")).json()
        assert client.post(f"/collaboration/projects/{project_id}/transfer-ownership", headers=headers("outsider"), json={"member_email": USERS["editor"]["email"], "expected_version": current["version"]}).status_code == 403
        transfer = client.post(f"/collaboration/projects/{project_id}/transfer-ownership", headers=headers("owner"), json={"member_email": USERS["editor"]["email"], "expected_version": current["version"]})
        assert transfer.status_code == 200, transfer.text
        current = client.get(f"/collaboration/projects/{project_id}", headers=headers("editor")).json()
        archived = client.post(f"/collaboration/projects/{project_id}/archive", headers=headers("editor"), json={"expected_version": current["version"]})
        assert archived.status_code == 200 and archived.json()["archived_at"]
        restored = client.post(f"/collaboration/projects/{project_id}/restore", headers=headers("editor"), json={"expected_version": archived.json()["version"]})
        assert restored.status_code == 200 and restored.json()["archived_at"] is None

        analytics = client.get("/admin/collaboration/analytics", headers=headers("owner"))
        assert analytics.status_code == 200 and analytics.json()["totals"]["active_projects"] >= 1
        activity = client.get(f"/collaboration/projects/{project_id}/activity", headers=headers("editor")).json()
        assert {"file.added", "project.renamed", "project.ownership_transferred", "project.archived", "project.restored"} <= {item["action"] for item in activity}
        assert client.delete(f"/collaboration/files/{file_id}", headers=headers("editor")).status_code == 204
        file_id = None
        print("PASS V3: mentions, durable notifications/read state, unread, live persistent reactions, isolated files, lifecycle/OCC, analytics/audit")
    finally:
        if file_id: client.delete(f"/collaboration/files/{file_id}", headers=headers("owner"))
        if project_id:
            with collaboration._connection() as connection, connection.cursor() as db: db.execute("DELETE FROM ctc_collab.projects WHERE id=%s", (project_id,))
        collaboration.authenticate_token = original_auth
        main.app.dependency_overrides.clear()


if __name__ == "__main__": run()
