"""Stub AI Router for the acceptance test: canned, deterministic answers, no provider.

It speaks the subset of the router API the platform uses:
  GET  /health, GET /v1/models, POST /v1/modality
  POST /v1/chat/completions   (artifact planning JSON when the system prompt asks for it,
                               otherwise a short narration; streaming supported)
  POST /v1/images/generations and /v1/images/edits (a real 1x1 PNG, base64)
"""
import base64
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PNG_1X1 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="

SPECS = {
    "docx": {"spec": {"artifact_type": "docx", "title": "Weekly Progress Report", "subtitle": "Cedar Grove (synthetic)", "author": "Site team", "blocks": [
        {"type": "heading", "text": "Status", "level": 1},
        {"type": "paragraph", "text": "Planned 62%, actual 57%: five percentage points behind plan."},
        {"type": "bullets", "items": ["Block delivery delayed by one week", "Additional masonry crew starts 14 August"]},
        {"type": "table", "table": {"headers": ["Package", "Planned %", "Actual %"], "rows": [["Substructure", 100, 100], ["Superstructure", 62, 57]]}},
        {"type": "heading", "text": "Next steps", "level": 2},
        {"type": "numbered", "items": ["Confirm crew mobilisation", "Re-baseline the programme"]}]}},
    "xlsx": {"spec": {"artifact_type": "xlsx", "title": "BOQ Estimate", "sheets": [
        {"name": "BOQ", "columns": [{"header": "Item", "format": "text"}, {"header": "Description", "format": "text", "width": 36},
                                    {"header": "Unit", "format": "text"}, {"header": "Quantity", "format": "decimal"},
                                    {"header": "Rate", "format": "currency"}, {"header": "Amount", "format": "currency"}],
         "rows": [["1.1", "Concrete C30 in slabs", "m3", 120, 95.5, {"formula": "=D2*E2"}],
                  ["1.2", "Blockwork 200mm", "m2", 480, 38, {"formula": "=D3*E3"}]],
         "totals": {"Amount": "sum"}},
        {"name": "Summary", "columns": [{"header": "Metric", "format": "text"}, {"header": "Value", "format": "percent"}],
         "rows": [["Contingency", 0.07]], "as_table": False}]}},
    "pptx": {"spec": {"artifact_type": "pptx", "title": "CTC ARCH AI Platform", "slides": [
        {"type": "title", "title": "CTC ARCH AI Platform", "subtitle": "Internal multi-model assistant"},
        {"type": "bullets", "title": "What it does", "bullets": ["Routes requests to the best model", "Generates documents", "Tracks cost"], "notes": "Speaker notes."},
        {"type": "table", "title": "Benchmark", "table": {"headers": ["Model", "Quality"], "rows": [["Luna", 9.36], ["Sol", 9.59]]}},
        {"type": "section", "title": "Next steps"},
        {"type": "bullets", "title": "Roadmap", "bullets": ["Pilot", "Feedback", "Scale"]}]}},
}
IMAGE_RE = re.compile(r"\b(generate|create|make|produce|design|draw|render)\b.{0,80}\b(image|picture|photo|illustration|render)", re.I)
EDIT_RE = re.compile(r"\b(edit|change|replace|remove|add|keep)\b", re.I)
ANALYZE_RE = re.compile(r"\b(describe|explain|analy[sz]e|identify|inspect)\b", re.I)


class Handler(BaseHTTPRequestHandler):
    def _json(self, status, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print("stub-router", self.command, self.path, fmt % args, flush=True)

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"status": "ok"})
        if self.path in ("/v1/models", "/models"):
            return self._json(200, {"object": "list", "data": [{"id": "ctc-arch-auto", "object": "model", "created": 0, "owned_by": "ctc-arch"}]})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        if self.path.endswith("/images/edits"):
            assert b'name="image[]"' in raw and b'name="prompt"' in raw
            return self._json(
                200, {"created": 0, "data": [{"b64_json": PNG_1X1}]},
                headers={"x-ctc-model-used": "openai/gpt-image-stub", "x-ctc-model-alias": "ctc-openai-image"},
            )
        payload = json.loads(raw or b"{}")
        if self.path.endswith("/modality"):
            prompt = payload.get("prompt", "")
            if payload.get("has_image") and EDIT_RE.search(prompt):
                modality = "image_editing"
            elif payload.get("has_image") and ANALYZE_RE.search(prompt):
                modality = "image_analysis"
            else:
                modality = "image_generation" if IMAGE_RE.search(prompt) else "text"
            return self._json(200, {"modality": modality, "reason": "stub"})
        if self.path.endswith("/images/generations"):
            return self._json(
                200, {"created": 0, "data": [{"b64_json": PNG_1X1}]},
                headers={"x-ctc-model-used": "openai/gpt-image-stub", "x-ctc-model-alias": "ctc-openai-image"},
            )
        if self.path.endswith("/chat/completions") or self.path.endswith("/artifacts/completions"):
            messages = payload.get("messages", [])
            system = " ".join(m.get("content", "") for m in messages if m.get("role") == "system")
            kind = next((k for k in ("docx", "xlsx", "pptx") if f'artifact_type "{k}"' in system), None)
            if kind:
                content = json.dumps(SPECS[kind])
            elif "<context>" in system:
                content = "Done. The requested file or image is attached to this message."
            else:
                content = "Stub reply: " + (messages[-1].get("content", "") if messages else "")[:80]
            model = "Claude Opus (stub)" if self.path.endswith("/artifacts/completions") else "GPT-5.6 Luna (stub)"
            if payload.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                chunk = {"id": "stub", "object": "chat.completion.chunk", "model": model,
                         "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                done = {"id": "stub", "object": "chat.completion.chunk", "model": model, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
                self.wfile.write(f"data: {json.dumps(done)}\n\ndata: [DONE]\n\n".encode())
                return
            return self._json(200, {"id": "stub", "object": "chat.completion", "model": model,
                                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
                              headers={"x-litellm-provider": "stub"})
        self._json(404, {"error": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
