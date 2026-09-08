"""Live-container Collaboration V2 reliability, presence, typing and RBAC checks."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import collaboration
import main
from auth import require_authenticated_user


USERS = {
    "owner": {"id": "v2-owner", "name": "V2 Owner", "email": "v2-owner@example.invalid", "role": "user"},
    "editor": {"id": "v2-editor", "name": "V2 Editor", "email": "v2-editor@example.invalid", "role": "user"},
    "viewer": {"id": "v2-viewer", "name": "V2 Viewer", "email": "v2-viewer@example.invalid", "role": "user"},
    "outsider": {"id": "v2-outsider", "name": "V2 Outsider", "email": "v2-outsider@example.invalid", "role": "user"},
}


def fake_user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if token not in USERS:
        raise HTTPException(status_code=401, detail="invalid test token")
    return USERS[token]


def headers(user):
    return {"Authorization": f"Bearer {user}"}


def receive_type(socket, expected, attempts=20):
    for _ in range(attempts):
        event = socket.receive_json()
        if event.get("type") == expected:
            return event
    raise AssertionError(f"Did not receive {expected}")


def connect(socket, user, chat_id):
    socket.send_json({"type": "authenticate", "token": user})
    receive_type(socket, "authenticated")
    socket.send_json({"type": "join_chat", "chat_id": chat_id})
    receive_type(socket, "joined")


def run():
    main.app.dependency_overrides[require_authenticated_user] = fake_user
    original_auth = collaboration.authenticate_token
    collaboration.authenticate_token = lambda token: USERS[token]
    client = TestClient(main.app)
    project_id = None
    try:
        project = client.post("/collaboration/projects", headers=headers("owner"), json={"name": "V2 Acceptance"})
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]
        for user, role in (("editor", "editor"), ("viewer", "viewer")):
            response = client.post(
                f"/collaboration/projects/{project_id}/members", headers=headers("owner"),
                json={"email": USERS[user]["email"], "display_name": USERS[user]["name"], "role": role},
            )
            assert response.status_code == 201, response.text
        chat = client.post(
            f"/collaboration/projects/{project_id}/chats", headers=headers("editor"), json={"title": "Recovery"}
        )
        assert chat.status_code == 201, chat.text
        chat_id = chat.json()["id"]

        # Project presence is scoped separately from chat presence.
        with client.websocket_connect(f"/collaboration/projects/{project_id}/ws") as owner_project, \
             client.websocket_connect(f"/collaboration/projects/{project_id}/ws") as editor_project:
            owner_project.send_json({"type": "authenticate", "token": "owner"})
            receive_type(owner_project, "project.joined")
            editor_project.send_json({"type": "authenticate", "token": "editor"})
            receive_type(editor_project, "project.joined")
            people = receive_type(owner_project, "project.presence")["users"]
            while len({person["user_id"] for person in people}) < 2:
                people = receive_type(owner_project, "project.presence")["users"]
            assert {person["user_id"] for person in people} == {USERS["owner"]["id"], USERS["editor"]["id"]}

        with client.websocket_connect("/collaboration/ws") as owner_socket, client.websocket_connect("/collaboration/ws") as editor_socket:
            connect(owner_socket, "owner", chat_id)
            connect(editor_socket, "editor", chat_id)
            people = receive_type(owner_socket, "presence")["users"]
            while len({person["user_id"] for person in people}) < 2:
                people = receive_type(owner_socket, "presence")["users"]
            assert len({person["user_id"] for person in people}) == 2

            editor_socket.send_json({"type": "typing", "active": True})
            typing = receive_type(owner_socket, "typing")
            assert typing["users"] == [{"user_id": USERS["editor"]["id"], "name": USERS["editor"]["name"]}]
            time.sleep(4.3)
            assert receive_type(owner_socket, "typing")["users"] == []

        first = client.post(
            f"/collaboration/chats/{chat_id}/messages", headers=headers("owner"),
            json={"content": "Before disconnect", "generate_ai": False},
        ).json()["message"]
        cursor = client.get(f"/collaboration/chats/{chat_id}/sync", headers=headers("editor")).json()["cursor"]
        second = client.post(
            f"/collaboration/chats/{chat_id}/messages", headers=headers("editor"),
            json={"content": "While disconnected", "generate_ai": False},
        ).json()["message"]
        recovered = client.get(
            f"/collaboration/chats/{chat_id}/sync",
            params={"after_sequence": cursor["max_sequence"], "updated_after": cursor["server_time"]},
            headers=headers("owner"),
        ).json()
        assert [item["id"] for item in recovered["messages"]] == [second["id"]]
        complete = client.get(f"/collaboration/chats/{chat_id}/sync", headers=headers("owner")).json()["messages"]
        assert len({item["id"] for item in complete}) == len(complete)
        assert [item["sequence"] for item in complete] == sorted(item["sequence"] for item in complete)

        assert client.get(f"/collaboration/projects/{project_id}/activity", headers=headers("outsider")).status_code == 403
        assert client.post(
            f"/collaboration/chats/{chat_id}/messages", headers=headers("viewer"),
            json={"content": "Denied", "generate_ai": False},
        ).status_code == 403
        with client.websocket_connect("/collaboration/ws") as denied:
            denied.send_json({"type": "authenticate", "token": "outsider"})
            receive_type(denied, "authenticated")
            denied.send_json({"type": "join_chat", "chat_id": chat_id})
            try:
                denied.receive_json()
                raise AssertionError("Unauthorized WebSocket was not closed")
            except WebSocketDisconnect as error:
                assert error.code == 4403

        activity = client.get(f"/collaboration/projects/{project_id}/activity", headers=headers("owner")).json()
        actions = {event["action"] for event in activity}
        assert {"project.created", "member.added", "chat.created", "message.sent"} <= actions
        assert all(event["actor_user_id"] and event["actor_name"] and event["created_at"] for event in activity)
        assert {first["id"], second["id"]} <= {event["message_id"] for event in activity if event["message_id"]}
        print("PASS V2: scoped presence, typing expiry, cursor recovery, dedup/order, REST+WS RBAC, durable audit")
    finally:
        if project_id:
            with collaboration._connection() as connection, connection.cursor() as db:
                db.execute("DELETE FROM ctc_collab.projects WHERE id=%s", (project_id,))
        collaboration.authenticate_token = original_auth
        main.app.dependency_overrides.clear()


if __name__ == "__main__":
    run()
