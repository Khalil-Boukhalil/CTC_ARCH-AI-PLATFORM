"""Unit tests for the Open WebUI artifact dispatch module (no Open WebUI runtime).

Run with:  py -3.12 -m pytest -q openwebui-custom/tests
The module only imports Open WebUI internals lazily inside the handler, so the
pure logic is testable here; the handler itself is exercised with stubbed
modules injected into sys.modules.
"""
from __future__ import annotations

import base64
import importlib
import io
import sys
import types
from pathlib import Path

import pytest
from starlette.responses import FileResponse

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "backend" / "open_webui" / "utils" / "ctc_artifacts.py"

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def load_module(monkeypatch, base_url="http://artifact-service:8100", key="internal-key"):
    monkeypatch.setenv("CTC_ARTIFACT_SERVICE_BASE_URL", base_url)
    monkeypatch.setenv("CTC_ARTIFACT_SERVICE_API_KEY", key)
    spec = importlib.util.spec_from_file_location("ctc_artifacts_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status, payload):
        self.status, self._payload = status, payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, content_type=None):
        return self._payload


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        status, payload = self.routes[url.rsplit("/", 1)[-1]]
        return FakeResponse(status, payload)


def session_factory(session):
    async def factory():
        return session
    return factory


# ------------------------------------------------------------------ feature flag / intent
def test_feature_disabled_without_configuration(monkeypatch):
    module = load_module(monkeypatch, base_url="", key="")
    assert module.artifact_feature_enabled() is False


@pytest.mark.asyncio
async def test_detection_requires_auto_model_and_skips_internal_requests(monkeypatch):
    module = load_module(monkeypatch)
    session = FakeSession({"intent": (200, {"artifact": True, "artifact_type": "xlsx"})})
    assert await module.detect_artifact_request(session_factory(session), {"model": "other", "messages": [{"role": "user", "content": "Create an Excel file"}]}) is None
    assert await module.detect_artifact_request(session_factory(session), {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Create an Excel file"}]}, internal=True) is None
    assert session.calls == []
    verdict = await module.detect_artifact_request(session_factory(session), {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Create an Excel file"}]})
    assert verdict["artifact_type"] == "xlsx"
    assert session.calls[0]["headers"]["Authorization"] == "Bearer internal-key"
    assert session.calls[0]["json"] == {"prompt": "Create an Excel file"}


@pytest.mark.asyncio
async def test_detection_failures_fall_back_to_text_path(monkeypatch):
    module = load_module(monkeypatch)
    form = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Create an Excel file"}]}
    assert await module.detect_artifact_request(session_factory(FakeSession({"intent": (500, {})})), form) is None
    assert await module.detect_artifact_request(session_factory(FakeSession({"intent": (200, {"artifact": False})})), form) is None
    assert await module.detect_artifact_request(session_factory(FakeSession({"intent": (200, {"artifact": True, "artifact_type": "exe"})})), form) is None

    async def broken():
        raise ConnectionError("down")
    assert await module.detect_artifact_request(broken, form) is None


def test_latest_user_text_handles_multipart_content(monkeypatch):
    module = load_module(monkeypatch)
    messages = [{"role": "user", "content": [{"type": "text", "text": "Create a Word"}, {"type": "image_url", "image_url": {"url": "x"}}]},
                {"role": "assistant", "content": "ok"}]
    assert module.latest_user_text(messages) == "Create a Word"


# ------------------------------------------------------------------ payload safety
@pytest.mark.asyncio
async def test_request_artifact_validates_payload(monkeypatch):
    module = load_module(monkeypatch)
    good = base64.b64encode(b"PK\x03\x04" + b"x" * 100).decode()
    messages = [{"role": "user", "content": "Create an Excel file"}]
    ok = FakeSession({"generate": (200, {"content_type": XLSX_TYPE, "content_base64": good, "filename": "a.xlsx"})})
    body = await module.request_artifact(session_factory(ok), artifact_type="xlsx", messages=messages, user_headers={"X-OpenWebUI-User-Id": "u1"})
    assert body["_content"].startswith(b"PK") and ok.calls[0]["headers"]["X-OpenWebUI-User-Id"] == "u1"
    assert ok.calls[0]["json"] == {"artifact_type": "xlsx", "messages": messages}

    for routes in (
        {"generate": (422, {"error": {"type": "invalid_specification"}})},
        {"generate": (200, {"content_type": "text/html", "content_base64": good})},
        {"generate": (200, {"content_type": XLSX_TYPE, "content_base64": "not-base64!!"})},
        {"generate": (200, {"content_type": XLSX_TYPE, "content_base64": base64.b64encode(b"<html>").decode()})},
        {"generate": (200, {"content_type": XLSX_TYPE, "content_base64": base64.b64encode(b"PK" + b"x" * (module.CTC_ARTIFACT_MAX_BYTES + 1)).decode()})},
    ):
        with pytest.raises(RuntimeError):
            await module.request_artifact(session_factory(FakeSession(routes)), artifact_type="xlsx", messages=messages, user_headers={})


@pytest.mark.parametrize("name,expected", [
    ("Estimate.xlsx", "Estimate.xlsx"), ("../../etc/passwd.xlsx", "passwd.xlsx"), ("evil.exe", "artifact.xlsx"),
    ("", "artifact.xlsx"), ("dir/sub/report.xlsx", "report.xlsx"), ("x" * 200 + ".xlsx", ("x" * 200 + ".xlsx")[:80]),
])
def test_safe_filename_second_line_of_defence(monkeypatch, name, expected):
    module = load_module(monkeypatch)
    assert module.safe_filename(name, "xlsx") == expected


def test_file_event_payload_matches_frontend_contract(monkeypatch):
    module = load_module(monkeypatch)
    item = types.SimpleNamespace(id="f-1", filename="Estimate.xlsx")
    payload = module.file_event_payload(item, "/api/v1/files/f-1/content", XLSX_TYPE, 1234)
    assert payload == {"type": "file", "id": "f-1", "name": "Estimate.xlsx", "url": "/api/v1/files/f-1/content",
                       "size": 1234, "content_type": XLSX_TYPE,
                       "meta": {"content_type": XLSX_TYPE, "ctc_artifact": True}}


def test_download_control_uses_native_authenticated_file_api():
    component = (ROOT / "frontend" / "src" / "lib" / "ctc" / "ArtifactDownloadButton.svelte").read_text(encoding="utf-8")
    assert "getFileContentById(item.id)" in component
    assert "link.download = item.name" in component
    assert "fetch('http" not in component and "Authorization" not in component


# ------------------------------------------------------------------ handler with stubbed Open WebUI
def install_openwebui_stubs(monkeypatch, uploads, links, session, source_path=None):
    async def get_file_content_by_id(file_id, user):
        if source_path is None or user.id != "emp-1":
            return None
        return FileResponse(source_path)

    async def upload_file_handler(request, file, metadata, process, user):
        uploads.append({"filename": file.filename, "content": file.file.read(), "metadata": metadata, "process": process, "user": user.id,
                        "content_type": file.headers.get("content-type")})
        return types.SimpleNamespace(id="file-123", filename=file.filename)

    class Chats:
        @staticmethod
        async def insert_chat_files(chat_id, message_id, file_ids, user_id):
            links.append((chat_id, message_id, file_ids, user_id))

    def add_or_update_system_message(content, messages, append=False):
        return [{"role": "system", "content": content}, *messages]

    async def get_session():
        return session

    async def record_work_product_attribution(**kwargs):
        if kwargs.get("metadata") and kwargs.get("model_used"):
            kwargs["metadata"]["work_product_model"] = kwargs["model_used"]
            kwargs["metadata"]["work_product_type"] = kwargs["work_product_type"]

    modules = {
        "open_webui": types.ModuleType("open_webui"),
        "open_webui.models": types.ModuleType("open_webui.models"),
        "open_webui.models.chats": types.SimpleNamespace(Chats=Chats),
        "open_webui.routers": types.ModuleType("open_webui.routers"),
        "open_webui.routers.files": types.SimpleNamespace(
            upload_file_handler=upload_file_handler, get_file_content_by_id=get_file_content_by_id
        ),
        "open_webui.utils": types.ModuleType("open_webui.utils"),
        "open_webui.utils.ctc_images": types.SimpleNamespace(
            record_work_product_attribution=record_work_product_attribution
        ),
        "open_webui.utils.misc": types.SimpleNamespace(add_or_update_system_message=add_or_update_system_message),
        "open_webui.utils.session_pool": types.SimpleNamespace(get_session=get_session),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)


class FakeRequest:
    def __init__(self):
        self.app = types.SimpleNamespace(url_path_for=lambda name, id: f"/api/v1/files/{id}/content")
        self.state = types.SimpleNamespace(internal=False)


@pytest.mark.asyncio
async def test_handler_stores_links_emits_and_adds_context(monkeypatch):
    module = load_module(monkeypatch)
    content = b"PK\x03\x04" + b"real-xlsx-bytes" * 10
    session = FakeSession({"generate": (200, {"content_type": XLSX_TYPE, "content_base64": base64.b64encode(content).decode(),
                                              "filename": "Estimate_Project.xlsx", "model_display_name": "GPT-5.6 Luna",
                                              "summary": {"sheets": [{"name": "Estimate", "rows": 2, "columns": 2}]}, "attempts": 1})})
    uploads, links, events = [], [], []
    install_openwebui_stubs(monkeypatch, uploads, links, session)

    async def emitter(event):
        events.append(event)

    user = types.SimpleNamespace(id="emp-1", name="Employee", email="e@x", role="user")
    form = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Create an Excel estimate"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-1"}, "__event_emitter__": emitter}

    result = await module.chat_artifact_generation_handler(FakeRequest(), form, extra, user, {"artifact": True, "artifact_type": "xlsx"})

    assert uploads[0]["filename"] == "Estimate_Project.xlsx" and uploads[0]["content"] == content
    assert uploads[0]["process"] is False and uploads[0]["user"] == "emp-1" and uploads[0]["content_type"] == XLSX_TYPE
    assert uploads[0]["metadata"]["chat_id"] == "chat-1" and uploads[0]["metadata"]["ctc_artifact"]["model_display_name"] == "GPT-5.6 Luna"
    assert links == [("chat-1", "msg-1", ["file-123"], "emp-1")]
    assert [event["type"] for event in events] == ["status", "status", "files"]
    file_event = events[-1]["data"]["files"][0]
    assert file_event["type"] == "file" and file_event["url"] == "/api/v1/files/file-123/content" and file_event["name"] == "Estimate_Project.xlsx"
    assert file_event["meta"]["ctc_artifact"] == {"artifact_type": "xlsx"}
    assert result["messages"][0]["role"] == "system"
    assert "Estimate_Project.xlsx" in result["messages"][0]["content"] and "GPT-5.6 Luna" in result["messages"][0]["content"]
    assert session.calls[0]["headers"]["X-OpenWebUI-User-Id"] == "emp-1" and session.calls[0]["headers"]["X-OpenWebUI-Chat-Id"] == "chat-1"
    assert result["messages"][-1]["content"] == "Create an Excel estimate"  # user prompt untouched


@pytest.mark.parametrize(
    ("artifact_type", "content_type"),
    [
        ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("xlsx", XLSX_TYPE),
        ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ],
)
@pytest.mark.asyncio
async def test_each_office_artifact_attributes_the_planning_model(monkeypatch, artifact_type, content_type):
    module = load_module(monkeypatch)
    content = b"PK\x03\x04" + b"office-bytes" * 8
    session = FakeSession({"generate": (200, {
        "content_type": content_type,
        "content_base64": base64.b64encode(content).decode(),
        "filename": f"Output.{artifact_type}",
        "model_display_name": "Claude Opus 5",
    })})
    uploads, links, events = [], [], []
    install_openwebui_stubs(monkeypatch, uploads, links, session)

    async def emitter(event):
        events.append(event)

    user = types.SimpleNamespace(id="emp-1", name="E", email="e@x", role="user")
    form = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Create it"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-1"}, "__event_emitter__": emitter}
    await module.chat_artifact_generation_handler(
        FakeRequest(), form, extra, user, {"artifact": True, "artifact_type": artifact_type}
    )
    assert extra["__metadata__"]["work_product_model"] == "Claude Opus 5"
    assert extra["__metadata__"]["work_product_type"] == artifact_type


@pytest.mark.parametrize(
    ("artifact_type", "content_type"),
    [
        ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("xlsx", XLSX_TYPE),
        ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ],
)
@pytest.mark.asyncio
async def test_office_edit_versions_source_links_owner_and_attributes_specialist(
    monkeypatch, tmp_path, artifact_type, content_type
):
    module = load_module(monkeypatch)
    source = b"PK\x03\x04" + b"original-office" * 10
    edited = b"PK\x03\x04" + b"edited-office" * 10
    source_path = tmp_path / f"source.{artifact_type}"; source_path.write_bytes(source)
    session = FakeSession({"edit": (200, {
        "content_type": content_type, "content_base64": base64.b64encode(edited).decode(),
        "filename": f"source_v2.{artifact_type}", "model_display_name": "Claude Opus 5",
        "summary": {}, "attempts": 1, "version": 2,
    })})
    uploads, links, events = [], [], []
    install_openwebui_stubs(monkeypatch, uploads, links, session, source_path)

    async def emitter(event): events.append(event)

    user = types.SimpleNamespace(id="emp-1", name="E", email="e@x", role="user")
    form = {"messages": [{"role": "user", "content": "Update the previous file"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-2"}, "__event_emitter__": emitter}
    active = {"id": "source-file", "name": f"source.{artifact_type}", "artifact_type": artifact_type,
              "meta": {"data": {"ctc_artifact": {"version": 1}}}}
    result = await module.chat_artifact_edit_handler(FakeRequest(), form, extra, user, active)
    assert source_path.read_bytes() == source
    assert uploads[0]["content"] == edited and uploads[0]["user"] == "emp-1"
    marker = uploads[0]["metadata"]["ctc_artifact"]
    assert marker["source_file_id"] == "source-file" and marker["version"] == 2
    assert links == [("chat-1", "msg-2", ["file-123"], "emp-1")]
    assert extra["__metadata__"]["work_product_model"] == "Claude Opus 5"
    assert extra["__metadata__"]["work_product_type"] == artifact_type
    assert session.calls[0]["json"]["source_filename"] == f"source.{artifact_type}"
    assert any(event["type"] == "files" for event in events)
    assert "source_v2" in result["messages"][0]["content"]


@pytest.mark.asyncio
async def test_uploaded_office_file_starts_version_two_and_non_owner_is_denied(monkeypatch, tmp_path):
    module = load_module(monkeypatch)
    source_path = tmp_path / "uploaded.docx"; source_path.write_bytes(b"PK\x03\x04source")
    session = FakeSession({})
    uploads, links = [], []
    install_openwebui_stubs(monkeypatch, uploads, links, session, source_path)
    active = {"id": "uploaded", "name": "uploaded.docx", "artifact_type": "docx", "meta": {}}
    form = {"messages": [{"role": "user", "content": "remove conclusion"}]}
    extra = {"__metadata__": {"chat_id": "chat", "message_id": "msg"}}
    stranger = types.SimpleNamespace(id="stranger")
    await module.chat_artifact_edit_handler(FakeRequest(), form, extra, stranger, active)
    assert uploads == [] and links == [] and session.calls == []


@pytest.mark.asyncio
async def test_handler_failure_keeps_chat_alive_with_failure_context(monkeypatch):
    module = load_module(monkeypatch)
    session = FakeSession({"generate": (422, {"error": {"type": "invalid_specification"}})})
    uploads, links, events = [], [], []
    install_openwebui_stubs(monkeypatch, uploads, links, session)

    async def emitter(event):
        events.append(event)

    user = types.SimpleNamespace(id="emp-1", name="E", email="e@x", role="user")
    form = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Create a Word report"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-1"}, "__event_emitter__": emitter}
    result = await module.chat_artifact_generation_handler(FakeRequest(), form, extra, user, {"artifact": True, "artifact_type": "docx"})
    assert uploads == [] and links == []
    assert events[-1]["type"] == "status" and events[-1]["data"]["done"] is True
    assert "could not produce it (invalid specification)" in result["messages"][0]["content"]
