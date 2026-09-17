"""Acceptance test against the throwaway stack (no provider calls).

1. sign up the first (admin) user and a second plain user
2. for each of: Word / Excel / PowerPoint / image prompts, create a chat and run
   a chat completion through Open WebUI (which dispatches to the artifact
   service or the image path, both backed by the stub router)
3. verify the assistant message carries a file, download it through the
   authenticated files API, and parse it with the real Office libraries
4. verify another user and an anonymous client cannot download it
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import uuid

import httpx
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

BASE = os.getenv("ARTIFACT_E2E_BASE_URL", "http://127.0.0.1:18081").rstrip("/")
PROMPTS = [
    ("docx", "Create a Word progress report for week 34 of the Cedar Grove project."),
    ("xlsx", "Create an Excel BOQ from this information: concrete 120 m3 at 95.5, blockwork 480 m2 at 38."),
    ("pptx", "Create a PowerPoint presentation about the CTC ARCH AI platform, 5 slides."),
    ("image", "Generate an image of this design concept: a modern villa at sunset."),
]
CONTENT_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def wait_ready(client: httpx.Client) -> None:
    for _ in range(90):
        try:
            if client.get(f"{BASE}/health").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise SystemExit("open-webui did not become ready")


def signup(client: httpx.Client, name: str, email: str, password: str) -> tuple[str, str]:
    response = client.post(f"{BASE}/api/v1/auths/signup", json={"name": name, "email": email, "password": password})
    if response.status_code != 200:
        response = client.post(f"{BASE}/api/v1/auths/signin", json={"email": email, "password": password})
    response.raise_for_status()
    body = response.json()
    return body["token"], body["id"]


def run_chat(client: httpx.Client, token: str, prompt: str) -> tuple[str, str]:
    """Create the chat the way the frontend does: the backend builds the message tree."""
    headers = {"Authorization": f"Bearer {token}"}
    user_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
    now = int(time.time())
    completion = client.post(f"{BASE}/api/chat/completions", headers=headers, json={
        "model": "ctc-arch-auto", "stream": False,
        "messages": [{"role": "user", "content": prompt}],
        "parent_id": None, "id": assistant_id, "session_id": "e2e",
        "user_message": {"id": user_id, "parentId": None, "childrenIds": [assistant_id], "role": "user",
                         "content": prompt, "timestamp": now, "models": ["ctc-arch-auto"]},
        "background_tasks": {"title_generation": False, "tags_generation": False, "follow_up_generation": False},
    }, timeout=180)
    if completion.status_code != 200:
        raise SystemExit(f"chat completion failed: {completion.status_code} {completion.text[:300]}")
    chats = client.get(f"{BASE}/api/v1/chats/?page=1", headers=headers).json()
    chat_id = chats[0]["id"]
    return chat_id, assistant_id


def assistant_message(client: httpx.Client, token: str, chat_id: str, assistant_id: str) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    for _ in range(60):
        chat = client.get(f"{BASE}/api/v1/chats/{chat_id}", headers=headers).json()
        message = chat["chat"]["history"]["messages"].get(assistant_id, {})
        if message.get("files") and message.get("content"):
            return message
        time.sleep(1)
    raise SystemExit(f"assistant message never received a file: {json.dumps(message)[:400]}")


def main() -> None:
    results = []
    with httpx.Client(timeout=60) as client:
        wait_ready(client)
        admin, admin_id = signup(client, "E2E Admin", "e2e-admin@example.invalid", "e2e-admin-password-123")
        client.post(f"{BASE}/api/v1/auths/add", headers={"Authorization": f"Bearer {admin}"},
                    json={"name": "E2E Other", "email": "e2e-other@example.invalid", "password": "e2e-other-password-123", "role": "user"})
        other, _ = signup(client, "E2E Other", "e2e-other@example.invalid", "e2e-other-password-123")
        for kind, prompt in PROMPTS:
            chat_id, assistant_id = run_chat(client, admin, prompt)
            message = assistant_message(client, admin, chat_id, assistant_id)
            file = message["files"][0]
            url = file["url"] if file["url"].startswith("/") else f"/api/v1/files/{file.get('id')}/content"
            stored, stored_context = {}, {}
            if kind != "image":
                metadata_response = client.get(
                    f"{BASE}/api/v1/files/{file['id']}", headers={"Authorization": f"Bearer {admin}"}
                )
                metadata_response.raise_for_status()
                stored = metadata_response.json()
                stored_context = stored.get("meta", {}).get("data", {})
            owner = client.get(f"{BASE}{url}", headers={"Authorization": f"Bearer {admin}"})
            stranger = client.get(f"{BASE}{url}", headers={"Authorization": f"Bearer {other}"})
            anonymous = client.get(f"{BASE}{url}")
            entry = {"kind": kind, "file_type": file["type"], "name": file.get("name"), "size": file.get("size"),
                     "file_id": file.get("id"), "owner_matches": stored.get("user_id") == admin_id,
                     "chat_id": stored_context.get("chat_id"),
                     "message_id": stored_context.get("message_id"),
                     "artifact_marker": file.get("meta", {}).get("ctc_artifact"),
                     "owner_download": owner.status_code, "other_user_download": stranger.status_code, "anonymous_download": anonymous.status_code,
                     "assistant_text": message["content"][:120], "content_disposition": owner.headers.get("content-disposition")}
            body = owner.content
            if kind == "docx":
                document = Document(io.BytesIO(body)); entry["parsed"] = f"{len(document.paragraphs)} paragraphs, {len(document.tables)} tables, title={document.core_properties.title!r}"
                assert owner.headers["content-type"].startswith(CONTENT_TYPES["docx"])
            elif kind == "xlsx":
                workbook = load_workbook(io.BytesIO(body)); entry["parsed"] = f"sheets={workbook.sheetnames}, F4={workbook['BOQ']['F4'].value}"
                assert owner.headers["content-type"].startswith(CONTENT_TYPES["xlsx"])
            elif kind == "pptx":
                presentation = Presentation(io.BytesIO(body))
                first_slide_text = next(
                    (shape.text for shape in presentation.slides[0].shapes if getattr(shape, "has_text_frame", False) and shape.text.strip()),
                    "",
                )
                entry["parsed"] = f"{len(presentation.slides)} slides, title={first_slide_text!r}"
                assert owner.headers["content-type"].startswith(CONTENT_TYPES["pptx"])
            else:
                entry["parsed"] = f"image bytes={len(body)}, png={body[:8] == bytes.fromhex('89504e470d0a1a0a')}, content-type={owner.headers.get('content-type')}"
            assert owner.status_code == 200 and stranger.status_code == 404 and anonymous.status_code in (401, 403, 404), entry
            if kind != "image":
                assert stored.get("user_id") == admin_id, entry
                assert stored_context.get("chat_id") == chat_id, entry
                assert stored_context.get("message_id") == assistant_id, entry
                assert file.get("meta", {}).get("ctc_artifact"), entry
                assert "attachment" in owner.headers.get("content-disposition", "").lower(), entry
                assert file.get("name") in owner.headers.get("content-disposition", ""), entry
            results.append(entry)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    sys.exit(main())
