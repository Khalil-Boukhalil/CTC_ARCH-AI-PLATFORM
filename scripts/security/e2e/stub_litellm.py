"""Fake LiteLLM for the security acceptance stack. No provider is ever called.

Behaves like the parts of LiteLLM the AI Router uses:
  * requires the router's upstream key (like LiteLLM's master key),
  * answers chat completions (artifact specs, Office edit plans, narration; streaming),
    image generations and multipart image edits with deterministic content,
  * writes a "LiteLLM_SpendLogs" row per successful call the way LiteLLM's
    user_header_mappings does (user from X-OpenWebUI-User-Id, call id from
    x-litellm-call-id), so attribution and budget linking are exercised end to end.
Every received call is recorded (never the key itself) and exposed at GET /_records.
"""
import base64
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg2

EXPECTED_KEY = os.environ["STUB_LITELLM_KEY"]
PNG_1X1 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
SPEND_PER_CALL = 0.001
RECORDS, LOCK = [], threading.Lock()

SPECS = {
    "docx": {"spec": {"artifact_type": "docx", "title": "Security Test Report", "blocks": [
        {"type": "heading", "text": "Status", "level": 1},
        {"type": "paragraph", "text": "Synthetic content for the security acceptance test."}]}},
    "xlsx": {"spec": {"artifact_type": "xlsx", "title": "Security Test Sheet", "sheets": [
        {"name": "Data", "columns": [{"header": "Item", "format": "text"}, {"header": "Amount", "format": "currency"}],
         "rows": [["Concrete", 100], ["Masonry", 50]], "totals": {"Amount": "sum"}}]}},
    "pptx": {"spec": {"artifact_type": "pptx", "title": "Security Test Deck", "slides": [
        {"type": "title", "title": "Security Test Deck", "subtitle": "Synthetic"},
        {"type": "bullets", "title": "Points", "bullets": ["One", "Two"]}]}},
}
EDIT_PLANS = {
    "docx": {"artifact_type": "docx", "operations": [{"op": "add_section", "heading": "Reviewed", "paragraphs": ["Edited by owner."]}]},
    "xlsx": {"artifact_type": "xlsx", "operations": [{"op": "add_sheet", "sheet": "Reviewed", "rows": [["Edited by owner"]]}]},
    "pptx": {"artifact_type": "pptx", "operations": [{"op": "add_slide", "title": "Reviewed", "bullets": ["Edited by owner"]}]},
}


def record_spend(call_type, model, headers):
    user_id = headers.get("x-openwebui-user-id") or "default_user_id"
    call_id = headers.get("x-litellm-call-id") or str(uuid.uuid4())
    connection = psycopg2.connect(host=os.environ["POSTGRES_HOST"], dbname=os.environ["POSTGRES_DB"],
                                  user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"])
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute(
                'INSERT INTO "LiteLLM_SpendLogs" (request_id, call_type, spend, "startTime", model, model_group, '
                'custom_llm_provider, metadata, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)',
                (str(uuid.uuid4()), call_type, SPEND_PER_CALL, datetime.now(timezone.utc).replace(tzinfo=None),
                 f"stub/{model}", model, "stub",
                 json.dumps({"user_api_key_user_id": user_id, "litellm_call_id": call_id}), "success"),
            )
    finally:
        connection.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("stub-litellm", self.command, self.path, fmt % args, flush=True)

    def _json(self, status, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _headers(self):
        return {key.lower(): value for key, value in self.headers.items()}

    def _authorized(self):
        return self.headers.get("Authorization", "") == f"Bearer {EXPECTED_KEY}"

    def _record(self, kind, headers, body_keys, text=""):
        entry = {
            "kind": kind, "path": self.path,
            "authorized_with_router_key": self._authorized(),
            "authorization_present": bool(headers.get("authorization")),
            "user_id": headers.get("x-openwebui-user-id"),
            "user_email": headers.get("x-openwebui-user-email"),
            "call_id": headers.get("x-litellm-call-id"),
            "body_keys": sorted(body_keys), "text": text[:4000],
        }
        with LOCK:
            RECORDS.append(entry)

    def do_GET(self):
        if self.path.startswith("/health"):
            return self._json(200, {"status": "healthy"})
        if self.path == "/_records":
            with LOCK:
                return self._json(200, list(RECORDS))
        self._json(404, {"error": "not found"})

    def do_POST(self):
        headers = self._headers()
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/_reset":
            with LOCK:
                RECORDS.clear()
            return self._json(200, {"ok": True})
        if "/images/edits" in self.path:
            self._record("image_edit", headers, [], raw[:2000].decode("latin-1"))
            if not self._authorized():
                return self._json(401, {"error": {"message": "invalid key"}})
            record_spend("aimage_edit", "ctc-openai-image", headers)
            return self._json(200, {"created": 0, "data": [{"b64_json": PNG_1X1}]},
                              {"x-litellm-model-name": "gpt-image-stub", "x-litellm-response-cost": str(SPEND_PER_CALL)})
        payload = json.loads(raw or b"{}")
        if self.path.endswith("/images/generations"):
            self._record("image_generation", headers, payload.keys(), payload.get("prompt", ""))
            if not self._authorized():
                return self._json(401, {"error": {"message": "invalid key"}})
            record_spend("aimage_generation", payload.get("model", ""), headers)
            return self._json(200, {"created": 0, "data": [{"b64_json": PNG_1X1}]},
                              {"x-litellm-model-name": "gpt-image-stub", "x-litellm-response-cost": str(SPEND_PER_CALL)})
        if self.path.endswith("/chat/completions"):
            messages = payload.get("messages", [])
            text = json.dumps(messages)
            system = " ".join(m.get("content", "") for m in messages if m.get("role") == "system" and isinstance(m.get("content"), str))
            edit = re.search(r"edit planner.*?exactly '(docx|xlsx|pptx)'", system, re.S)
            generate = next((k for k in ("docx", "xlsx", "pptx") if f'artifact_type "{k}"' in system), None)
            kind = "artifact_edit" if edit else "artifact" if generate else "chat"
            self._record(kind, headers, payload.keys(), text)
            if not self._authorized():
                return self._json(401, {"error": {"message": "invalid key"}})
            if edit:
                content = json.dumps(EDIT_PLANS[edit.group(1)])
            elif generate:
                content = json.dumps(SPECS[generate])
            else:
                content = "Stub reply."
            record_spend("acompletion", payload.get("model", ""), headers)
            model = payload.get("model", "stub")
            if payload.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                chunk = {"id": "stub", "object": "chat.completion.chunk", "model": model,
                         "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}]}
                done = {"id": "stub", "object": "chat.completion.chunk", "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(done)}\n\ndata: [DONE]\n\n".encode())
                return
            return self._json(200, {"id": "stub", "object": "chat.completion", "model": model,
                                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
                              {"x-litellm-provider": "stub", "x-litellm-response-cost": str(SPEND_PER_CALL)})
        self._json(404, {"error": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 4000), Handler).serve_forever()
