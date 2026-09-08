"""Small-company collaboration concurrency check; removes all generated rows."""

import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
import collaboration, main
from auth import require_authenticated_user

USER_COUNT = 12
MESSAGE_COUNT = 36
USERS = {f"u{i}": {"id": f"load-user-{i}", "name": f"Load User {i}", "email": f"load-{i}@example.invalid", "role": "user"} for i in range(USER_COUNT)}


def fake_user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if token not in USERS: raise HTTPException(401, "bad load token")
    return USERS[token]


def headers(token): return {"Authorization": f"Bearer {token}"}


def receive_type(socket, expected):
    while True:
        event = socket.receive_json()
        if event.get("type") == expected: return event


def run():
    main.app.dependency_overrides[require_authenticated_user] = fake_user
    original_auth = collaboration.authenticate_token; collaboration.authenticate_token = lambda token: USERS[token]
    client = TestClient(main.app); project_id = None
    try:
        project = client.post("/collaboration/projects", headers=headers("u0"), json={"name": "Load Test"}).json(); project_id = project["id"]
        for i in range(1, USER_COUNT):
            response = client.post(f"/collaboration/projects/{project_id}/members", headers=headers("u0"), json={"email": USERS[f'u{i}']["email"], "display_name": USERS[f'u{i}']["name"], "role": "editor"})
            assert response.status_code == 201
        chat_id = client.post(f"/collaboration/projects/{project_id}/chats", headers=headers("u0"), json={"title": "Concurrent chat"}).json()["id"]
        starts = {}; latencies = {}; errors = []

        def send(index):
            token = f"u{index % USER_COUNT}"; starts[index] = time.perf_counter()
            with TestClient(main.app) as thread_client:
                response = thread_client.post(f"/collaboration/chats/{chat_id}/messages", headers=headers(token), json={"content": f"load-{index}", "generate_ai": False})
            if response.status_code != 201: errors.append((index, response.status_code)); return None
            latencies[index] = (time.perf_counter() - starts[index]) * 1000
            return response.json()["message"]

        with client.websocket_connect("/collaboration/ws") as observer:
            observer.send_json({"type": "authenticate", "token": "u0"}); receive_type(observer, "authenticated")
            observer.send_json({"type": "join_chat", "chat_id": chat_id}); receive_type(observer, "joined")
            with ThreadPoolExecutor(max_workers=USER_COUNT) as pool:
                sent = [item for item in pool.map(send, range(MESSAGE_COUNT)) if item]
            received = []
            while len(received) < len(sent):
                event = observer.receive_json()
                if event.get("type") == "message.created" and event["message"]["role"] == "user": received.append(event["message"])

        history = client.get(f"/collaboration/chats/{chat_id}/sync", headers=headers("u0")).json()["messages"]
        sent_ids = {item["id"] for item in sent}; history_ids = {item["id"] for item in history}
        assert not errors and len(sent) == MESSAGE_COUNT
        assert len(received) == MESSAGE_COUNT and len({item["id"] for item in received}) == MESSAGE_COUNT
        assert sent_ids == history_ids and [item["sequence"] for item in history] == list(range(1, MESSAGE_COUNT + 1))
        values = sorted(latencies.values())
        p95 = values[max(0, int(len(values) * .95) - 1)]
        print(f"PASS LOAD: users={USER_COUNT} messages={MESSAGE_COUNT} errors=0 duplicates=0 p50_ms={statistics.median(values):.1f} p95_ms={p95:.1f} max_ms={max(values):.1f}")
    finally:
        if project_id:
            with collaboration._connection() as connection, connection.cursor() as cursor: cursor.execute("DELETE FROM ctc_collab.projects WHERE id=%s", (project_id,))
        collaboration.authenticate_token = original_auth; main.app.dependency_overrides.clear()


if __name__ == "__main__": run()
