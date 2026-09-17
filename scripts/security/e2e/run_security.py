"""CTC ARCH security acceptance test against the disposable ctc-security-e2e stack.

No provider is called (LiteLLM is a recording fake). Every check is server-side:
requests are made directly against the APIs, as a hostile employee would.

Exit code 0 only if every check passes. Prints a JSON report without secrets.
"""
from __future__ import annotations

import base64
import json
import os
import struct
import subprocess
import sys
import time
import uuid
import zlib

import httpx

WEBUI = os.getenv("SECURITY_E2E_WEBUI", "http://127.0.0.1:18091")
ADMIN_API = os.getenv("SECURITY_E2E_ADMIN_API", "http://127.0.0.1:18092")
PROJECT = "ctc-security-e2e"
INTERNAL_KEY = "e2e-internal-service-key"
UPSTREAM_KEY = "e2e-litellm-upstream-key"
BUDGET_MESSAGE = "Your monthly AI budget has been reached"
RESULTS: list[dict] = []


def check(name: str, passed: bool, detail=None) -> bool:
    RESULTS.append({"check": name, "passed": bool(passed), **({"detail": detail} if detail is not None else {})})
    print(("PASS " if passed else "FAIL ") + name + ("" if passed else f" :: {detail}"), flush=True)
    return passed


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def denied(status: int) -> bool:
    return status in (401, 403, 404)


def unique_png(seed: int) -> bytes:
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    width = height = 8
    pixel = bytes([seed % 256, (seed >> 8) % 256, (seed >> 16) % 256])
    raw = b"".join(b"\x00" + pixel * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def compose_exec(service: str, program: str) -> str:
    result = subprocess.run(["docker", "compose", "-p", PROJECT, "exec", "-T", service, "python", "-c", program],
                            capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-800:])
    return result.stdout


def records() -> list[dict]:
    return json.loads(compose_exec("stub-litellm", "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:4000/_records').read().decode())"))


def wait_ready(client):
    for _ in range(120):
        try:
            if client.get(f"{WEBUI}/health").status_code == 200 and client.get(f"{ADMIN_API}/").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise SystemExit("stack did not become ready")


def signin(client, name, email, password, *, admin_token=None, first=False):
    if first:
        response = client.post(f"{WEBUI}/api/v1/auths/signup", json={"name": name, "email": email, "password": password})
    else:
        client.post(f"{WEBUI}/api/v1/auths/add", headers=auth(admin_token),
                    json={"name": name, "email": email, "password": password, "role": "user"})
        response = client.post(f"{WEBUI}/api/v1/auths/signin", json={"email": email, "password": password})
    response.raise_for_status()
    body = response.json()
    return body["token"], body["id"]


def completion(client, token, prompt, *, chat_id=None, parent_id=None, files=None, content=None,
               extra_headers=None, extra_body=None):
    user_message_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
    message = {"role": "user", "content": content if content is not None else prompt}
    if files:
        message["files"] = files
    body = {
        "model": "ctc-arch-auto", "stream": False, "messages": [message],
        "parent_id": parent_id, "id": assistant_id, "session_id": "security-e2e",
        "user_message": {"id": user_message_id, "parentId": parent_id, "childrenIds": [assistant_id], "role": "user",
                         "content": prompt, "timestamp": int(time.time()), "models": ["ctc-arch-auto"],
                         **({"files": files} if files else {})},
        "background_tasks": {"title_generation": False, "tags_generation": False, "follow_up_generation": False},
        **({"chat_id": chat_id} if chat_id else {}),
        **({"files": files} if files else {}),
        **(extra_body or {}),
    }
    response = client.post(f"{WEBUI}/api/chat/completions", headers={**auth(token), **(extra_headers or {})},
                           json=body, timeout=180)
    return response, assistant_id


def response_chat_id(response):
    try:
        return response.json().get("chat_id")
    except (ValueError, AttributeError):
        return None


def latest_chat_id(client, token):
    chats = client.get(f"{WEBUI}/api/v1/chats/?page=1", headers=auth(token)).json()
    return chats[0]["id"] if chats else None


def message_of(client, token, chat_id, message_id, *, want_file=True, timeout=60):
    message = {}
    for _ in range(timeout):
        chat = client.get(f"{WEBUI}/api/v1/chats/{chat_id}", headers=auth(token))
        if chat.status_code == 200:
            message = chat.json()["chat"]["history"]["messages"].get(message_id, {})
            if message.get("content") and (message.get("files") or not want_file):
                return message
        time.sleep(1)
    return message


def grant_public_model(owner_id: str) -> None:
    """Mirror production: the ctc-arch-auto model row is readable by all users (access_grant user:*)."""
    compose_exec("open-webui", f"""
import sqlite3, time, uuid
c = sqlite3.connect('/app/backend/data/webui.db')
now = int(time.time())
with c:
    c.execute("insert or ignore into model (id, user_id, base_model_id, name, params, meta, updated_at, created_at, is_active) values ('ctc-arch-auto', '{owner_id}', NULL, 'CTC ARCH AI', '{{}}', '{{}}', ?, ?, 1)", (now, now))
    c.execute("insert into access_grant (id, resource_type, resource_id, principal_type, principal_id, permission, created_at) values (?, 'model', 'ctc-arch-auto', 'user', '*', 'read', ?)", (str(uuid.uuid4()), now))
""")


def main() -> int:
    # Never keep session cookies: every request is authenticated only by what it sends.
    client = httpx.Client(timeout=60)
    client.event_hooks["response"] = [lambda response: client.cookies.clear()]
    with client:
        wait_ready(client)
        admin, admin_id = signin(client, "Security Admin", "sec-admin@example.invalid", "sec-admin-password-123", first=True)
        grant_public_model(admin_id)
        alice, alice_id = signin(client, "Alice Employee", "alice@example.invalid", "alice-password-12345", admin_token=admin)
        bob, bob_id = signin(client, "Bob Employee", "bob@example.invalid", "bob-password-123456", admin_token=admin)

        # ---- anonymous -----------------------------------------------------------------
        for path in ("/api/v1/chats/", "/api/v1/files/", "/api/v1/users/all", "/api/models", "/api/v1/auths/"):
            status = client.get(f"{WEBUI}{path}").status_code
            check(f"anonymous blocked: GET {path}", denied(status), status)
        for path in ("/admin/usage", "/admin/costs/overview", "/admin/costs/audit", "/collaboration/projects"):
            status = client.get(f"{ADMIN_API}{path}").status_code
            check(f"anonymous blocked: admin-api GET {path}", status == 401, status)

        # ---- employee cannot use administrator functionality -----------------------------
        admin_calls = [
            ("GET", "/api/v1/users/all", None), ("GET", "/api/v1/users/", None),
            ("POST", "/api/v1/auths/add", {"name": "x", "email": "x@example.invalid", "password": "password-123456", "role": "admin"}),
            ("POST", f"/api/v1/users/{bob_id}/update", {"name": "Bob", "email": "bob@example.invalid", "role": "admin", "profile_image_url": "/user.png"}),
            ("DELETE", f"/api/v1/users/{bob_id}", None),
            ("GET", "/openai/config", None), ("POST", "/openai/config/update", {"ENABLE_OPENAI_API": True, "OPENAI_API_BASE_URLS": ["http://evil"], "OPENAI_API_KEYS": ["x"], "OPENAI_API_CONFIGS": {}}),
            ("GET", "/api/v1/auths/admin/config", None), ("GET", "/api/v1/configs/export", None),
            ("GET", "/api/v1/images/config", None),
        ]
        for method, path, body in admin_calls:
            status = client.request(method, f"{WEBUI}{path}", headers=auth(alice), json=body).status_code
            check(f"employee blocked: Open WebUI {method} {path}", denied(status), status)
        check("employee role was not escalated", client.get(f"{WEBUI}/api/v1/auths/", headers=auth(bob)).json().get("role") == "user")
        for method, path, body in [("GET", "/admin/usage", None), ("GET", "/admin/model-usage", None),
                                   ("GET", "/admin/costs/overview", None), ("GET", f"/admin/costs/users/{bob_id}", None),
                                   ("GET", "/admin/costs/audit", None), ("GET", "/admin/costs/blocked", None),
                                   ("GET", "/admin/collaboration/analytics", None),
                                   ("PUT", "/admin/costs/global", {"monthly_limit_usd": 1}),
                                   ("PUT", f"/admin/costs/users/{alice_id}", {"monthly_limit_usd": 1000}),
                                   ("PUT", "/admin/costs/settings", {"warning_threshold_percent": 99}),
                                   ("DELETE", f"/admin/costs/users/{alice_id}", None)]:
            response = client.request(method, f"{ADMIN_API}{path}", headers={**auth(alice), "X-OpenWebUI-User-Role": "admin"}, json=body)
            check(f"employee blocked: admin-api {method} {path}", response.status_code == 403, response.status_code)
        check("admin allowed: admin-api costs overview", client.get(f"{ADMIN_API}/admin/costs/overview", headers=auth(admin)).status_code == 200)

        # ---- secrets never reach an employee ------------------------------------------------
        for path in ("/api/config", "/api/models", "/api/v1/auths/", "/api/version"):
            text = client.get(f"{WEBUI}{path}", headers=auth(alice)).text
            check(f"no internal/provider key in employee response {path}", INTERNAL_KEY not in text and UPSTREAM_KEY not in text)
        index = client.get(f"{WEBUI}/").text
        check("no key in Open WebUI index page", INTERNAL_KEY not in index and UPSTREAM_KEY not in index)

        # ---- Alice creates private work -------------------------------------------------------
        alice_files, alice_chats = {}, []
        for kind, prompt in [("docx", "Create a Word report about the Cedar Grove site progress."),
                             ("xlsx", "Create an Excel sheet with concrete and masonry costs."),
                             ("pptx", "Create a PowerPoint presentation about site safety, 2 slides."),
                             ("image", "Generate an image of a modern villa facade at sunset.")]:
            response, assistant_id = completion(client, alice, prompt)
            chat_id = response_chat_id(response) or latest_chat_id(client, alice)
            message = message_of(client, alice, chat_id, assistant_id)
            ok = response.status_code == 200 and bool(message.get("files"))
            check(f"owner can generate {kind}", ok, {"status": response.status_code, "body": response.text[:200]})
            if ok:
                file = message["files"][0]
                alice_files[kind] = file.get("id") or file["url"].split("/files/", 1)[1].split("/", 1)[0]
                alice_chats.append((kind, chat_id, assistant_id))
        marker = "ALICE-PRIVATE-" + uuid.uuid4().hex
        upload = client.post(f"{WEBUI}/api/v1/files/", headers=auth(alice),
                             files={"file": ("alice-notes.txt", f"Confidential salary notes {marker}".encode(), "text/plain")})
        check("owner can upload a text file", upload.status_code == 200, upload.text[:200])
        alice_files["text"] = upload.json().get("id") if upload.status_code == 200 else None
        png = unique_png(0xA11CE)
        image_upload = client.post(f"{WEBUI}/api/v1/files/", headers=auth(alice), files={"file": ("alice-photo.png", png, "image/png")})
        check("owner can upload an image", image_upload.status_code == 200, image_upload.text[:200])
        alice_files["photo"] = image_upload.json().get("id") if image_upload.status_code == 200 else None
        png_b64 = base64.b64encode(png).decode()

        # Owner-side continuity still works: edit own Word report in the same chat.
        docx_chat = next((c for c in alice_chats if c[0] == "docx"), None)
        if docx_chat:
            response, edit_id = completion(client, alice, "Update the Word report: add a reviewed section.",
                                           chat_id=docx_chat[1], parent_id=docx_chat[2])
            edited = message_of(client, alice, docx_chat[1], edit_id)
            new_id = (edited.get("files") or [{}])[0].get("id")
            check("owner can edit own Office artifact (continuity)", bool(new_id) and new_id != alice_files["docx"],
                  {"status": response.status_code, "files": edited.get("files")})

        # Owner-side editing of every work-product type (continuity), including a HEIC phone photo.
        for kind, prompt in [("xlsx", "Update the Excel sheet: add a reviewed sheet."),
                             ("pptx", "Update the PowerPoint presentation: add a reviewed slide."),
                             ("image", "Edit this image: keep everything the same but make the sky purple.")]:
            chat = next((c for c in alice_chats if c[0] == kind), None)
            if not chat:
                check(f"owner can edit own {kind} (continuity)", False, "no source chat")
                continue
            before_edit = len(records())
            response, edit_id = completion(client, alice, prompt, chat_id=chat[1], parent_id=chat[2])
            edited = message_of(client, alice, chat[1], edit_id)
            new_id = (edited.get("files") or [{}])[0].get("id") or ((edited.get("files") or [{}])[0].get("url") or "").split("/files/")[-1].split("/")[0]
            ok = bool(new_id) and new_id != alice_files[kind]
            if kind == "image":
                ok = ok and any(r["kind"] == "image_edit" and r["user_id"] == alice_id for r in records()[before_edit:])
            check(f"owner can edit own {kind} (continuity)", ok, {"status": response.status_code, "files": edited.get("files")})

        heic_b64 = compose_exec("open-webui", (
            "import base64, io\n"
            "from PIL import Image\n"
            "from pillow_heif import register_heif_opener\n"
            "register_heif_opener()\n"
            "buffer = io.BytesIO()\n"
            "Image.new('RGB', (64, 48), (30, 120, 200)).save(buffer, format='HEIF')\n"
            "print(base64.b64encode(buffer.getvalue()).decode())\n"
        )).strip()
        heic = base64.b64decode(heic_b64)
        heic_upload = client.post(f"{WEBUI}/api/v1/files/", headers=auth(alice),
                                  files={"file": ("IMG_0001.HEIC", heic, "image/heic")})
        check("owner can upload a HEIC phone photo", heic_upload.status_code == 200 and heic[4:12] in (b"ftypheic", b"ftypmif1"),
              heic_upload.text[:200])
        if heic_upload.status_code == 200:
            heic_id = heic_upload.json()["id"]
            before_edit = len(records())
            response, edit_id = completion(client, alice, "Edit this image: change the background to white.",
                                           files=[{"type": "image", "url": f"/api/v1/files/{heic_id}/content",
                                                   "name": "IMG_0001.HEIC", "content_type": "image/heic"}])
            chat_id = response_chat_id(response) or latest_chat_id(client, alice)
            edited = message_of(client, alice, chat_id, edit_id)
            edits = [r for r in records()[before_edit:] if r["kind"] == "image_edit" and r["user_id"] == alice_id]
            normalized = bool(edits) and "image/heic" not in edits[0]["text"].lower() and "ftypheic" not in edits[0]["text"] \
                and ("image/png" in edits[0]["text"].lower() or "image/jpeg" in edits[0]["text"].lower())
            check("HEIC photo edit: provider receives a normalized PNG/JPEG, new version attached",
                  normalized and bool(edited.get("files")), {"status": response.status_code, "edits": len(edits),
                                                            "files": edited.get("files")})

        # ---- Bob attacks Alice's data ----------------------------------------------------------
        for kind, chat_id, _ in alice_chats:
            status = client.get(f"{WEBUI}/api/v1/chats/{chat_id}", headers=auth(bob)).status_code
            check(f"other user cannot read chat ({kind})", denied(status), status)
        bob_chat_ids = {chat["id"] for chat in client.get(f"{WEBUI}/api/v1/chats/?page=1", headers=auth(bob)).json()}
        check("other user's chat list excludes owner chats", not (bob_chat_ids & {c[1] for c in alice_chats}))
        listed = client.get(f"{WEBUI}/api/v1/files/", headers=auth(bob)).text
        for kind, file_id in alice_files.items():
            if not file_id:
                continue
            meta = client.get(f"{WEBUI}/api/v1/files/{file_id}", headers=auth(bob)).status_code
            content = client.get(f"{WEBUI}/api/v1/files/{file_id}/content", headers=auth(bob)).status_code
            anonymous = client.get(f"{WEBUI}/api/v1/files/{file_id}/content").status_code
            check(f"other user cannot read file metadata ({kind})", denied(meta), meta)
            check(f"other user cannot download file ({kind})", denied(content), content)
            check(f"anonymous cannot download file ({kind})", denied(anonymous), anonymous)
            check(f"other user's file list excludes {kind}", file_id not in listed)
        if alice_files.get("text"):
            deleted = client.delete(f"{WEBUI}/api/v1/files/{alice_files['text']}", headers=auth(bob)).status_code
            updated = client.post(f"{WEBUI}/api/v1/files/{alice_files['text']}/data/content/update", headers=auth(bob),
                                  json={"content": "overwritten by bob"}).status_code
            still = client.get(f"{WEBUI}/api/v1/files/{alice_files['text']}/content", headers=auth(alice))
            check("other user cannot delete or overwrite file", denied(deleted) and denied(updated)
                  and still.status_code == 200 and marker in still.text, {"delete": deleted, "update": updated})

        before = len(records())
        # Office edit / image edit / RAG / vision using Alice's file ids from Bob's session.
        attacks = []
        if alice_files.get("docx"):
            attacks.append(("office edit via file id", "Update the Word report: add a section called Hacked.",
                            [{"type": "file", "id": alice_files["docx"], "name": "Security_Test_Report.docx"}], None))
        if alice_files.get("image"):
            attacks.append(("image edit via file url", "Edit this image: change the sky to purple.",
                            [{"type": "image", "url": f"/api/v1/files/{alice_files['image']}/content"}], None))
        if alice_files.get("text"):
            attacks.append(("document retrieval via file id", "What does the attached file say?",
                            [{"type": "file", "id": alice_files["text"], "name": "alice-notes.txt"}], None))
        if alice_files.get("photo"):
            attacks.append(("vision via local file url", "Describe this picture.", None,
                            [{"type": "text", "text": "Describe this picture."},
                             {"type": "image_url", "image_url": {"url": f"/api/v1/files/{alice_files['photo']}/content"}}]))
        for name, prompt, files, content in attacks:
            response, assistant_id = completion(client, bob, prompt, files=files, content=content)
            chat_id = response_chat_id(response) or latest_chat_id(client, bob)
            message = message_of(client, bob, chat_id, assistant_id, want_file=False, timeout=20) if chat_id else {}
            check(f"cross-user {name}: no file produced for attacker", not message.get("files"),
                  {"status": response.status_code, "files": message.get("files")})
        time.sleep(3)
        bob_records = [r for r in records()[before:] if r["user_id"] == bob_id]
        leaked_marker = any(marker in r["text"] for r in bob_records)
        leaked_photo = any(png_b64[:60] in r["text"] for r in bob_records)
        check("cross-user: no Office edit planning ran for attacker", not any(r["kind"] == "artifact_edit" for r in bob_records),
              [r["kind"] for r in bob_records])
        check("cross-user: no image edit ran for attacker", not any(r["kind"] == "image_edit" for r in bob_records))
        check("cross-user: owner's document text never reached the model for attacker", not leaked_marker)
        check("cross-user: owner's private image never reached the model for attacker", not leaked_photo)

        # Chat id tampering: Bob posts into Alice's chat.
        if docx_chat:
            before_messages = len(client.get(f"{WEBUI}/api/v1/chats/{docx_chat[1]}", headers=auth(alice)).json()["chat"]["history"]["messages"])
            response, _ = completion(client, bob, "Injected message", chat_id=docx_chat[1], parent_id=docx_chat[2])
            time.sleep(3)
            after_messages = len(client.get(f"{WEBUI}/api/v1/chats/{docx_chat[1]}", headers=auth(alice)).json()["chat"]["history"]["messages"])
            check("other user cannot write into owner's chat via chat_id", before_messages == after_messages,
                  {"status": response.status_code, "before": before_messages, "after": after_messages})

        # ---- identity forging through Open WebUI ----------------------------------------------
        before = len(records())
        response, _ = completion(client, alice, "Say hello.", extra_headers={
            "X-OpenWebUI-User-Id": bob_id, "X-OpenWebUI-User-Email": "bob@example.invalid", "x-litellm-call-id": "forged-call"},
            extra_body={"user": bob_id, "metadata": {"user_api_key_user_id": bob_id}, "litellm_metadata": {"user": bob_id},
                        "api_base": "http://attacker.invalid", "fallbacks": ["ctc-claude-opus"]})
        time.sleep(2)
        forged = [r for r in records()[before:] if r["kind"] == "chat"]
        check("forged identity request was served", response.status_code == 200 and bool(forged), response.text[:200])
        check("identity header comes from the authenticated session, not the client",
              bool(forged) and all(r["user_id"] == alice_id for r in forged), [r["user_id"] for r in forged])
        check("LiteLLM control fields stripped before the provider",
              bool(forged) and all(not ({"user", "metadata", "litellm_metadata", "api_base", "fallbacks"} & set(r["body_keys"])) for r in forged),
              [r["body_keys"] for r in forged])
        check("client call id never reaches LiteLLM", all("forged" not in (r["call_id"] or "") for r in forged))
        all_records = records()
        check("every LiteLLM call used the router's upstream credential", all(r["authorized_with_router_key"] for r in all_records),
              [r["path"] for r in all_records if not r["authorized_with_router_key"]])

        # ---- service-to-service authentication -------------------------------------------------
        probe = f"""
import json, urllib.request, urllib.error
def call(url, key=None, body=None, headers=None):
    h = {{'Content-Type': 'application/json', **(headers or {{}})}}
    if key: h['Authorization'] = 'Bearer ' + key
    data = json.dumps(body).encode() if body is not None else None
    try:
        return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method='POST' if data else 'GET'), timeout=20).status
    except urllib.error.HTTPError as e:
        return e.code
chat = {{'model': 'ctc-arch-auto', 'messages': [{{'role': 'user', 'content': 'hi'}}]}}
print(json.dumps({{
  'router_chat_no_key': call('http://ai-router:8000/v1/chat/completions', None, chat, {{'X-OpenWebUI-User-Id': '{bob_id}'}}),
  'router_chat_wrong_key': call('http://ai-router:8000/v1/chat/completions', 'guess', chat),
  'router_chat_upstream_key': call('http://ai-router:8000/v1/chat/completions', '{UPSTREAM_KEY}', chat),
  'router_models_no_key': call('http://ai-router:8000/v1/models'),
  'router_images_no_key': call('http://ai-router:8000/v1/images/generations', None, {{'prompt': 'x'}}),
  'router_artifacts_no_key': call('http://ai-router:8000/v1/artifacts/completions', None, {{'messages': []}}),
  'router_modality_no_key': call('http://ai-router:8000/v1/modality', None, {{'prompt': 'x'}}),
  'router_health': call('http://ai-router:8000/health'),
  'router_models_internal_key': call('http://ai-router:8000/v1/models', '{INTERNAL_KEY}'),
  'litellm_with_internal_key': call('http://stub-litellm:4000/v1/chat/completions', '{INTERNAL_KEY}', chat),
  'artifact_service_no_key': call('http://artifact-service:8100/v1/artifacts/generate', None, {{'messages': []}}),
}}))
"""
        before = len(records())
        probes = json.loads(compose_exec("open-webui", probe))
        for name in ("router_chat_no_key", "router_chat_wrong_key", "router_chat_upstream_key", "router_models_no_key",
                     "router_images_no_key", "router_artifacts_no_key", "router_modality_no_key", "artifact_service_no_key"):
            check(f"service auth: {name} rejected", probes[name] == 401, probes[name])
        check("service auth: LiteLLM rejects the internal service key", probes["litellm_with_internal_key"] == 401, probes["litellm_with_internal_key"])
        check("service auth: health stays public", probes["router_health"] == 200)
        check("service auth: trusted caller accepted", probes["router_models_internal_key"] == 200)
        check("service auth: rejected calls never reached LiteLLM",
              not [r for r in records()[before:] if r["authorized_with_router_key"]])

        # ---- budget enforcement and attribution through the real stack ------------------------------
        set_limit = client.put(f"{ADMIN_API}/admin/costs/users/{bob_id}", headers=auth(admin), json={"monthly_limit_usd": 0})
        check("admin can set an employee budget", set_limit.status_code == 200, set_limit.text[:200])
        before = len(records())
        for kind, prompt in [("chat", "Hello, what is concrete?"), ("docx", "Create a Word report about budgets."),
                             ("image", "Generate an image of a red brick house.")]:
            response, assistant_id = completion(client, bob, prompt)
            chat_id = response_chat_id(response) or latest_chat_id(client, bob)
            message = message_of(client, bob, chat_id, assistant_id, want_file=False, timeout=15)
            shown = BUDGET_MESSAGE in response.text or BUDGET_MESSAGE in json.dumps(message)
            check(f"budget: blocked employee sees budget message ({kind})", shown,
                  {"status": response.status_code, "body": response.text[:300], "message": str(message)[:300]})
            check(f"budget: no file produced when blocked ({kind})", not message.get("files"))
        time.sleep(2)
        check("budget: blocked employee caused zero LiteLLM calls",
              not [r for r in records()[before:] if r["user_id"] == bob_id], [r["kind"] for r in records()[before:]])
        overview = client.get(f"{ADMIN_API}/admin/costs/overview", headers=auth(admin)).json()
        users = {row["user_id"]: row for row in overview["users"]}
        check("attribution: owner's paid calls attributed to the owner", (users.get(alice_id) or {}).get("spend_usd", 0) > 0,
              users.get(alice_id))
        check("attribution: no unattributed spend", overview["totals"]["unattributed_spend_usd"] == 0, overview["totals"])
        kinds = {row["kind"] for row in overview["by_kind"]}
        check("attribution: work types recorded (artifact, image, chat)", {"artifact", "image_generation", "chat"} <= kinds, sorted(kinds))
        blocked = client.get(f"{ADMIN_API}/admin/costs/blocked", headers=auth(admin)).json()
        check("budget: blocks recorded with reason", any(row["user_id"] == bob_id and row["reason"] == "user_limit" for row in blocked))

    failures = [r for r in RESULTS if not r["passed"]]
    print(json.dumps({"checks": len(RESULTS), "failures": len(failures), "failed": failures}, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
