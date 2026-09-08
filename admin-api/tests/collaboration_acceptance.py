"""Live-container acceptance test for Collaboration V1 (no production data retained)."""

import asyncio
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

import collaboration
import main
from auth import require_authenticated_user


STATE = Path("/tmp/ctc-collaboration-acceptance.json")
USERS = {
    "owner": {"id": "collab-test-owner", "name": "Test Owner", "email": "collab-owner@example.invalid", "role": "user"},
    "editor": {"id": "collab-test-editor", "name": "Test Editor", "email": "collab-editor@example.invalid", "role": "user"},
    "viewer": {"id": "collab-test-viewer", "name": "Test Viewer", "email": "collab-viewer@example.invalid", "role": "user"},
    "outsider": {"id": "collab-test-outsider", "name": "Test Outsider", "email": "collab-outsider@example.invalid", "role": "user"},
}


def fake_user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if token not in USERS:
        raise HTTPException(status_code=401, detail="invalid test token")
    request.state.openwebui_token = token
    request.state.openwebui_user = USERS[token]
    return USERS[token]


def headers(user):
    return {"Authorization": f"Bearer {user}"}


def receive_type(socket, expected, attempts=12):
    for _ in range(attempts):
        event = socket.receive_json()
        if event.get("type") == expected:
            return event
    raise AssertionError(f"Did not receive {expected}")


def setup():
    main.app.dependency_overrides[require_authenticated_user] = fake_user
    original_auth = collaboration.authenticate_token
    collaboration.authenticate_token = lambda token: USERS[token]
    client = TestClient(main.app)
    project_id = None
    try:
        project = client.post("/collaboration/projects", headers=headers("owner"), json={"name": "Acceptance Project"})
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]
        for user, role in (("editor", "editor"), ("viewer", "viewer")):
            result = client.post(
                f"/collaboration/projects/{project_id}/members", headers=headers("owner"),
                json={"email": USERS[user]["email"], "display_name": USERS[user]["name"], "role": role},
            )
            assert result.status_code == 201, result.text

        # Tests A/B: separate identities access the same project and chat.
        for user in ("owner", "editor", "viewer"):
            result = client.get(f"/collaboration/projects/{project_id}", headers=headers(user))
            assert result.status_code == 200 and result.json()["current_user_role"] == ("owner" if user == "owner" else user)
        with client.websocket_connect(f"/collaboration/projects/{project_id}/ws") as project_socket:
            project_socket.send_json({"type": "authenticate", "token": "owner"})
            receive_type(project_socket, "project.joined")
            chat = client.post(f"/collaboration/projects/{project_id}/chats", headers=headers("editor"), json={"title": "Acceptance Chat"})
            assert chat.status_code == 201, chat.text
            chat_id = chat.json()["id"]
            assert receive_type(project_socket, "chat.created")["chat"]["id"] == chat_id

        # Test C: Redis/WebSocket propagates a new message to both live clients.
        with client.websocket_connect("/collaboration/ws") as first, client.websocket_connect("/collaboration/ws") as second:
            for socket, user in ((first, "owner"), (second, "editor")):
                socket.send_json({"type": "authenticate", "token": user})
                receive_type(socket, "authenticated")
                socket.send_json({"type": "join_chat", "chat_id": chat_id})
                receive_type(socket, "joined")
            sent = client.post(
                f"/collaboration/chats/{chat_id}/messages", headers=headers("editor"),
                json={"content": "Real-time test", "generate_ai": False},
            )
            assert sent.status_code == 201, sent.text
            assert receive_type(first, "message.created")["message"]["content"] == "Real-time test"
            assert receive_type(second, "message.created")["message"]["content"] == "Real-time test"

        # Test D: concurrent requests get unique, authoritative database sequences.
        def concurrent_send(user):
            with TestClient(main.app) as thread_client:
                return thread_client.post(
                    f"/collaboration/chats/{chat_id}/messages", headers=headers(user),
                    json={"content": f"Concurrent {user}", "generate_ai": False},
                )

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(concurrent_send, ("owner", "editor")))
        assert all(response.status_code == 201 for response in responses), [response.text for response in responses]
        sequences = [response.json()["message"]["sequence"] for response in responses]
        assert len(set(sequences)) == 2
        history = client.get(f"/collaboration/chats/{chat_id}/messages", headers=headers("owner")).json()
        assert [item["sequence"] for item in history] == sorted(item["sequence"] for item in history)

        # Tests E/F: backend rejects viewer writes and outsider reads.
        denied_write = client.post(
            f"/collaboration/chats/{chat_id}/messages", headers=headers("viewer"),
            json={"content": "Must be denied", "generate_ai": False},
        )
        assert denied_write.status_code == 403
        denied_read = client.get(f"/collaboration/projects/{project_id}", headers=headers("outsider"))
        assert denied_read.status_code == 403

        # Test G: reconnect/reload obtains the complete permanent history.
        reloaded = client.get(f"/collaboration/chats/{chat_id}/messages", headers=headers("editor"))
        assert reloaded.status_code == 200 and len(reloaded.json()) == 3
        STATE.write_text(json.dumps({"project_id": project_id, "chat_id": chat_id, "messages": len(reloaded.json())}))
        print("PASS A-G: access, shared history, WebSocket fan-out, concurrent order, permissions, reconnect")
    except Exception:
        if project_id:
            cleanup(project_id)
        raise
    finally:
        collaboration.authenticate_token = original_auth
        main.app.dependency_overrides.clear()


def verify_after_redis_restart():
    state = json.loads(STATE.read_text())
    with closing(collaboration._connection()) as connection, collaboration._dict_cursor(connection) as cursor:
        cursor.execute("SELECT count(*) AS count FROM ctc_collab.messages WHERE chat_id=%s", (state["chat_id"],))
        assert cursor.fetchone()["count"] == state["messages"]
    cleanup(state["project_id"])
    STATE.unlink(missing_ok=True)
    print("PASS H: PostgreSQL messages survived Redis restart; test rows removed")


def verify_ai_pipeline():
    """Test shared-chat generation through Router/LiteLLM and clean its test data."""
    main.app.dependency_overrides[require_authenticated_user] = fake_user
    original_auth = collaboration.authenticate_token
    collaboration.authenticate_token = lambda token: USERS[token]
    client = TestClient(main.app)
    project_id = None
    try:
        project = client.post("/collaboration/projects", headers=headers("owner"), json={"name": "Acceptance AI Project"})
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]
        chat = client.post(f"/collaboration/projects/{project_id}/chats", headers=headers("owner"), json={"title": "AI Pipeline"})
        assert chat.status_code == 201, chat.text
        chat_id = chat.json()["id"]
        # Disconnect the viewing client after the first streamed delta. The
        # separate worker must continue and persist the one authoritative reply.
        with client.websocket_connect("/collaboration/ws") as socket:
            socket.send_json({"type": "authenticate", "token": "owner"})
            receive_type(socket, "authenticated")
            socket.send_json({"type": "join_chat", "chat_id": chat_id})
            receive_type(socket, "joined")
            result = client.post(
                f"/collaboration/chats/{chat_id}/messages", headers=headers("owner"),
                json={"content": "Reply using only the word OK.", "generate_ai": True},
            )
            assert result.status_code == 201, result.text
            receive_type(socket, "message.delta", attempts=50)
        assistant = None
        for _ in range(120):
            messages = client.get(f"/collaboration/chats/{chat_id}/sync", headers=headers("owner")).json()["messages"]
            assistant = next(item for item in messages if item["role"] == "assistant")
            if assistant["status"] in {"completed", "failed"}:
                break
            time.sleep(1)
        assert assistant["status"] == "completed" and assistant["content"].strip()
        assert len([item for item in messages if item["role"] == "assistant"]) == 1
        attributed = False
        for _ in range(20):
            with closing(collaboration._connection()) as connection, collaboration._dict_cursor(connection) as cursor:
                cursor.execute(
                    """SELECT count(*) AS count FROM "LiteLLM_SpendLogs"
                       WHERE metadata->>'user_api_key_user_id'=%s AND status='success'""",
                    (USERS["owner"]["id"],),
                )
                attributed = cursor.fetchone()["count"] >= 1
            if attributed:
                break
            time.sleep(0.5)
        assert attributed
        print("PASS shared-AI/J: shared AI used Router/LiteLLM and recorded employee-attributed analytics")
    finally:
        if project_id:
            cleanup(project_id)
        with closing(collaboration._connection()) as connection, connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM \"LiteLLM_SpendLogs\" WHERE metadata->>'user_api_key_user_id'=%s",
                (USERS["owner"]["id"],),
            )
            connection.commit()
        main.app.dependency_overrides.clear()
        collaboration.authenticate_token = original_auth


def cleanup(project_id):
    with closing(collaboration._connection()) as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM ctc_collab.projects WHERE id=%s", (project_id,))
        connection.commit()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"setup", "verify", "ai"}:
        raise SystemExit("Usage: collaboration_acceptance.py setup|verify|ai")
    {"setup": setup, "verify": verify_after_redis_restart, "ai": verify_ai_pipeline}[sys.argv[1]]()
