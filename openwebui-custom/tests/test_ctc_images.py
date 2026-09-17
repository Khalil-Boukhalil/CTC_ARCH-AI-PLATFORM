from __future__ import annotations

import base64
import importlib
import io
import sys
import types
from pathlib import Path

import pytest
from PIL import Image
from starlette.responses import FileResponse

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "backend" / "open_webui" / "utils" / "ctc_images.py"
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def load_module(monkeypatch):
    monkeypatch.setenv("CTC_AI_ROUTER_BASE_URL", "http://router.test/v1")
    monkeypatch.setenv("CTC_AI_ROUTER_API_KEY", "internal-key")
    spec = importlib.util.spec_from_file_location("ctc_images_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status, payload, headers=None):
        self.status, self.payload, self.headers = status, payload, headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, content_type=None):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = responses, []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        response = self.responses.pop(0)
        return response


def session_factory(session):
    async def factory():
        return session
    return factory


def test_collect_image_references_prefers_current_upload_and_supports_iterative_edit(monkeypatch):
    module = load_module(monkeypatch)
    messages = [
        {"role": "user", "files": [{"type": "image", "url": "/api/v1/files/original/content"}]},
        {"role": "assistant", "files": [{"type": "image", "url": "/api/v1/files/edit-1/content"}]},
        {"role": "user", "content": "Make the windows black"},
    ]
    assert module.collect_image_references(messages)[:2] == [
        "/api/v1/files/edit-1/content", "/api/v1/files/original/content"
    ]
    assert module.collect_image_references(messages, [{"id": "fresh", "content_type": "image/png"}])[0] == "fresh"


def image_bytes(image_format, size=(12, 8), *, mode="RGB", exif=None):
    output = io.BytesIO()
    image = Image.new(mode, size, (220, 40, 30, 160) if mode == "RGBA" else (220, 40, 30))
    options = {"exif": exif} if exif is not None else {}
    image.save(output, format=image_format, **options)
    return output.getvalue()


def test_heif_phone_image_is_normalized(monkeypatch):
    module = load_module(monkeypatch)
    source = image_bytes("HEIF")
    normalized, content_type, extension = module._normalize_source_image(source, "image/heic", 1024 * 1024)
    with Image.open(io.BytesIO(normalized)) as image:
        assert image.format == "JPEG" and image.size == (12, 8)
    assert content_type == "image/jpeg" and extension == ".jpg"


def test_webp_is_normalized_to_provider_compatible_image(monkeypatch):
    module = load_module(monkeypatch)
    source = image_bytes("WEBP", mode="RGBA")
    normalized, content_type, extension = module._normalize_source_image(source, "image/webp", 1024 * 1024)
    with Image.open(io.BytesIO(normalized)) as image:
        assert image.format == "PNG" and image.size == (12, 8)
    assert content_type == "image/png" and extension == ".png"


@pytest.mark.parametrize(("image_format", "content_type", "extension"), [
    ("JPEG", "image/jpeg", ".jpg"), ("PNG", "image/png", ".png"),
])
def test_existing_jpeg_and_png_remain_byte_identical(monkeypatch, image_format, content_type, extension):
    module = load_module(monkeypatch)
    source = image_bytes(image_format)
    normalized, actual_type, actual_extension = module._normalize_source_image(source, content_type, 1024 * 1024)
    assert normalized == source and actual_type == content_type and actual_extension == extension


def test_exif_orientation_is_applied_and_removed(monkeypatch):
    module = load_module(monkeypatch)
    exif = Image.Exif(); exif[274] = 6
    source = image_bytes("JPEG", size=(40, 20), exif=exif)
    normalized, content_type, extension = module._normalize_source_image(source, "image/jpeg", 1024 * 1024)
    with Image.open(io.BytesIO(normalized)) as image:
        assert image.size == (20, 40)
        assert image.getexif().get(274, 1) == 1
    assert normalized != source and content_type == "image/jpeg" and extension == ".jpg"


@pytest.mark.parametrize("source", [b"not an image", b"\x00\x01\x02", b""])
def test_invalid_or_corrupted_image_is_rejected(monkeypatch, source):
    module = load_module(monkeypatch)
    with pytest.raises(RuntimeError, match="image"):
        module._normalize_source_image(source, "image/heic", 1024 * 1024)


@pytest.mark.asyncio
async def test_heif_request_uses_normalized_multipart_without_changing_edit_route(monkeypatch):
    module = load_module(monkeypatch)
    session = FakeSession([FakeResponse(
        200, {"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]},
        {"x-ctc-model-used": "openai/gpt-image-test"},
    )])
    await module.request_image_edit(
        session_factory(session), prompt="Make it brighter", source=image_bytes("HEIF"),
        source_filename="iphone.heic", source_content_type="image/heic", user_headers={},
    )
    assert session.calls[0]["url"].endswith("/images/edits")
    fields = {options.get("name"): (options, headers, value)
              for options, headers, value in session.calls[0]["data"]._fields}
    options, headers, value = fields["image[]"]
    assert options.get("filename") == "iphone.jpg"
    assert headers.get("Content-Type") == "image/jpeg"
    with Image.open(io.BytesIO(value)) as image:
        assert image.format == "JPEG"


@pytest.mark.asyncio
async def test_analysis_request_remains_analysis_and_edit_request_is_explicit(monkeypatch):
    module = load_module(monkeypatch)
    session = FakeSession([
        FakeResponse(200, {"modality": "image_analysis"}),
        FakeResponse(200, {"modality": "image_editing"}),
    ])
    analysis = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Describe this image"}]}
    edit = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Change the facade to stone"}]}
    assert await module.detect_image_operation(session_factory(session), analysis, has_image=True) == "image_analysis"
    assert await module.detect_image_operation(session_factory(session), edit, has_image=True) == "image_editing"
    assert session.calls[0]["json"]["has_image"] is True


def install_openwebui_stubs(monkeypatch, source_path, session, uploads, links, updates):
    class Files:
        @staticmethod
        async def get_file_by_id_and_user_id(file_id, user_id):
            if user_id != "owner" or file_id not in {"original", "edit-1"}:
                return None
            version = 2 if file_id == "edit-1" else 1
            return types.SimpleNamespace(id=file_id, meta={"data": {"ctc_image": {"version": version}}})

    async def get_file_content_by_id(file_id, user):
        if user.id != "owner" or file_id not in {"original", "edit-1"}:
            return None
        return FileResponse(source_path)

    async def upload_file_handler(request, file, metadata, process, user):
        uploads.append({
            "id": "edited-new", "filename": file.filename, "content": file.file.read(),
            "metadata": metadata, "user": user.id, "process": process,
        })
        return types.SimpleNamespace(id="edited-new", filename=file.filename)

    class Chats:
        @staticmethod
        async def insert_chat_files(chat_id, message_id, file_ids, user_id):
            links.append((chat_id, message_id, file_ids, user_id))

        @staticmethod
        async def upsert_message_to_chat_by_id_and_message_id(chat_id, message_id, values):
            updates.append((chat_id, message_id, values))

    def add_or_update_system_message(content, messages, append=False):
        return [{"role": "system", "content": content}, *messages]

    async def get_session():
        return session

    modules = {
        "open_webui": types.ModuleType("open_webui"),
        "open_webui.models": types.ModuleType("open_webui.models"),
        "open_webui.models.chats": types.SimpleNamespace(Chats=Chats),
        "open_webui.models.files": types.SimpleNamespace(Files=Files),
        "open_webui.routers": types.ModuleType("open_webui.routers"),
        "open_webui.routers.files": types.SimpleNamespace(
            get_file_content_by_id=get_file_content_by_id, upload_file_handler=upload_file_handler
        ),
        "open_webui.utils": types.ModuleType("open_webui.utils"),
        "open_webui.utils.misc": types.SimpleNamespace(add_or_update_system_message=add_or_update_system_message),
        "open_webui.utils.session_pool": types.SimpleNamespace(get_session=get_session),
    }
    for name, value in modules.items():
        monkeypatch.setitem(sys.modules, name, value)


class FakeRequest:
    def __init__(self):
        self.app = types.SimpleNamespace(
            url_path_for=lambda name, id: f"/api/v1/files/{id}/content"
        )


@pytest.mark.asyncio
async def test_edit_preserves_original_stores_new_file_and_sets_attribution(monkeypatch, tmp_path):
    module = load_module(monkeypatch)
    source = tmp_path / "original.png"
    source.write_bytes(PNG_1X1)
    session = FakeSession([FakeResponse(
        200, {"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]},
        {"x-ctc-model-used": "openai/gpt-image-test", "x-ctc-model-alias": "ctc-openai-image"},
    )])
    uploads, links, updates, events = [], [], [], []
    install_openwebui_stubs(monkeypatch, source, session, uploads, links, updates)

    async def emitter(event):
        events.append(event)

    form = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Change the facade to stone"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-1"}, "__event_emitter__": emitter}
    user = types.SimpleNamespace(id="owner", name="Owner", email="owner@example.test", role="user")
    original_hash = source.read_bytes()

    result = await module.chat_image_edit_handler(
        FakeRequest(), form, extra, user, "/api/v1/files/original/content"
    )

    assert source.read_bytes() == original_hash
    assert uploads[0]["id"] == "edited-new" and uploads[0]["content"] == PNG_1X1
    assert uploads[0]["user"] == "owner" and uploads[0]["process"] is False
    assert uploads[0]["metadata"]["ctc_image"]["source_file_id"] == "original"
    assert uploads[0]["metadata"]["ctc_image"]["version"] == 2
    assert uploads[0]["filename"] == "edited-image_v2.png"
    multipart_fields = {headers.get("name") for headers, _, _ in session.calls[0]["data"]._fields}
    assert multipart_fields == {"prompt", "image[]"}
    assert "response_format" not in multipart_fields
    assert links == [("chat-1", "msg-1", ["edited-new"], "owner")]
    assert updates[-1][2]["workProductModel"] == "openai/gpt-image-test"
    assert any(event["type"] == "files" for event in events)
    assert extra["__metadata__"]["work_product_model"] == "openai/gpt-image-test"
    assert extra["__metadata__"]["work_product_type"] == "image_editing"
    assert "original image remains unchanged" in result["messages"][0]["content"]


@pytest.mark.asyncio
async def test_iterative_edit_versions_the_latest_result(monkeypatch, tmp_path):
    module = load_module(monkeypatch)
    source = tmp_path / "edit-1.png"
    source.write_bytes(PNG_1X1)
    session = FakeSession([FakeResponse(
        200, {"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]},
        {"x-ctc-model-used": "openai/gpt-image-test"},
    )])
    uploads, links, updates = [], [], []
    install_openwebui_stubs(monkeypatch, source, session, uploads, links, updates)
    form = {"messages": [{"role": "user", "content": "Update it again and make it more real"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-2"}}
    user = types.SimpleNamespace(id="owner")
    await module.chat_image_edit_handler(FakeRequest(), form, extra, user, "edit-1")
    assert uploads[0]["filename"] == "edited-image_v3.png"
    assert uploads[0]["metadata"]["ctc_image"] == {
        "operation": "editing", "source_file_id": "edit-1", "model_alias": None,
        "model_used": "openai/gpt-image-test", "version": 3,
    }


@pytest.mark.asyncio
async def test_non_owner_cannot_use_source_image(monkeypatch, tmp_path):
    module = load_module(monkeypatch)
    source = tmp_path / "original.png"
    source.write_bytes(PNG_1X1)
    session = FakeSession([])
    uploads, links, updates, events = [], [], [], []
    install_openwebui_stubs(monkeypatch, source, session, uploads, links, updates)

    async def emitter(event):
        events.append(event)

    form = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Edit this image"}]}
    extra = {"__metadata__": {"chat_id": "chat-1", "message_id": "msg-1"}, "__event_emitter__": emitter}
    stranger = types.SimpleNamespace(id="stranger", name="S", email="s@example.test", role="user")
    await module.chat_image_edit_handler(FakeRequest(), form, extra, stranger, "original")
    assert uploads == [] and links == [] and session.calls == []


def test_response_meta_prefers_work_product_and_keeps_normal_chat_fallback():
    component = (ROOT / "frontend" / "src" / "lib" / "ctc" / "ResponseMeta.svelte").read_text(encoding="utf-8")
    assert "message?.workProductModel ?? message?.actualModel" in component
    patch = (ROOT / "patches" / "ctc-model-attribution.patch").read_text(encoding="utf-8")
    assert "message.workProductModel = work_product_model" in patch


def test_saved_chat_helper_uses_pinned_openwebui_module():
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "from open_webui.utils.chat_id import is_saved_chat_id" in source
    assert "from open_webui.utils.misc import get_message_list" in source
