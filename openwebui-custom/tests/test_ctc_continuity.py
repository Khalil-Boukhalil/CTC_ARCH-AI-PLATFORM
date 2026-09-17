from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "backend" / "open_webui" / "utils" / "ctc_continuity.py"


def load_module():
    spec = importlib.util.spec_from_file_location("ctc_continuity_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module


@pytest.mark.parametrize(("prompt", "kind", "expected"), [
    ("Update it again and make it more real", "image", True),
    ("Change the windows", "image", True),
    ("Describe this building and identify issues", "image", False),
    ("Remove the conclusion", "docx", True),
    ("Summarize this document", "docx", False),
    ("Increase those values", "xlsx", True),
    ("Remove the last slide", "pptx", True),
    ("Make lunch", "docx", False),
])
def test_contextual_modification_intent(prompt, kind, expected):
    assert load_module().is_modification(prompt, kind) is expected


@pytest.mark.parametrize(("prompt", "kind"), [
    ("remove the part 2.2 as well", "docx"),
    ("make it more realistic as well", "image"),
    ("remove slide 4 as well", "pptx"),
    ("increase the material costs too", "xlsx"),
    ("change the title too", "docx"),
    ("also update the date", "docx"),
])
def test_active_work_product_continues_natural_edit_sequence(prompt, kind):
    assert load_module().is_modification(prompt, kind, active_work_product=True)


@pytest.mark.parametrize("prompt", [
    "What is the weather tomorrow?", "Make lunch", "Explain project management", "Thanks, that is all"
])
def test_active_work_product_does_not_capture_unrelated_followups(prompt):
    assert not load_module().is_modification(prompt, "docx", active_work_product=True)


def test_confirmation_requires_recent_modification_instruction():
    module = load_module()
    assert module.is_modification("Go ahead", "image", ["Change the windows to black"])
    assert not module.is_modification("Go ahead", "image", ["Describe the windows"])


def test_middleware_continuity_bypasses_internal_background_requests():
    patch = (ROOT / "patches" / "ctc-continuity.patch").read_text(encoding="utf-8")
    assert patch.count("getattr(request.state, 'internal', False) is not True") == 2


def install_stubs(monkeypatch, records, stored_messages=None):
    class Files:
        @staticmethod
        async def get_file_by_id_and_user_id(file_id, user_id):
            value = records.get((file_id, user_id))
            return types.SimpleNamespace(**value) if value else None
    class Chats:
        @staticmethod
        async def get_chat_by_id_and_user_id(chat_id, user_id):
            if not stored_messages: return None
            return types.SimpleNamespace(chat={"history": {"messages": stored_messages, "currentId": "last"}})
    modules = {
        "open_webui": types.ModuleType("open_webui"), "open_webui.models": types.ModuleType("open_webui.models"),
        "open_webui.models.files": types.SimpleNamespace(Files=Files),
        "open_webui.models.chats": types.SimpleNamespace(Chats=Chats),
        "open_webui.utils": types.ModuleType("open_webui.utils"),
        "open_webui.utils.chat_id": types.SimpleNamespace(is_saved_chat_id=lambda value: True),
        "open_webui.utils.misc": types.SimpleNamespace(get_message_list=lambda messages, current: list(messages.values())),
    }
    for name, value in modules.items(): monkeypatch.setitem(sys.modules, name, value)


def record(file_id, filename, created, generated=False):
    marker = {"ctc_image": {"version": 2}} if generated and filename.endswith(".png") else ({"ctc_artifact": {"artifact_type": filename.rsplit('.', 1)[-1]}} if generated else {})
    return {"id": file_id, "filename": filename, "created_at": created,
            "meta": {"name": filename, "content_type": "image/png" if filename.endswith(".png") else None, "data": marker}}


@pytest.mark.asyncio
async def test_latest_generated_image_is_active_and_new_upload_overrides(monkeypatch):
    module = load_module(); records = {
        ("original", "owner"): record("original", "original.png", 1),
        ("edit2", "owner"): record("edit2", "edited-image_v2.png", 2, True),
        ("fresh", "owner"): record("fresh", "fresh.png", 3),
    }
    install_stubs(monkeypatch, records)
    form = {"messages": [{"role": "user", "files": [{"id": "original"}]}, {"role": "assistant", "files": [{"id": "edit2"}]}, {"role": "user", "content": "make it more realistic"}]}
    active = await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="owner"))
    assert active["id"] == "edit2" and active["resolution"] == "latest_generated"
    active = await module.resolve_active_artifact(form, {"files": [{"id": "fresh"}]}, types.SimpleNamespace(id="owner"))
    assert active["id"] == "fresh" and active["resolution"] == "current_attachment"
    form["messages"][-1]["files"] = [{"id": "fresh"}]
    active = await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="owner"))
    assert active["id"] == "fresh" and active["resolution"] == "current_attachment"


@pytest.mark.asyncio
async def test_type_and_explicit_filename_resolve_among_multiple_artifacts(monkeypatch):
    module = load_module(); records = {
        ("word", "owner"): record("word", "Progress_Report.docx", 2, True),
        ("sheet", "owner"): record("sheet", "BOQ.xlsx", 3, True),
        ("slides", "owner"): record("slides", "Deck.pptx", 4, True),
    }
    install_stubs(monkeypatch, records)
    files = [{"id": "word"}, {"id": "sheet"}, {"id": "slides"}]
    form = {"messages": [{"role": "assistant", "files": files}, {"role": "user", "content": "remove the conclusion"}]}
    assert (await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="owner")))["id"] == "word"
    form["messages"][-1]["content"] = "Update BOQ.xlsx"
    active = await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="owner"))
    assert active["id"] == "sheet" and active["resolution"] == "explicit_filename"


@pytest.mark.parametrize(("kind", "filename", "prompt"), [
    ("docx", "AI_Platform_Progress_Report_v2.docx", "remove the part 2.2 as well"),
    ("image", "edited-image_v2.png", "make it more realistic as well"),
    ("pptx", "Presentation_v2.pptx", "remove slide 4 as well"),
    ("xlsx", "Estimate_v2.xlsx", "increase the material costs too"),
])
@pytest.mark.asyncio
async def test_successful_edit_followup_resolves_latest_version_and_triggers_edit(
    monkeypatch, kind, filename, prompt
):
    module = load_module()
    records = {("v1", "owner"): record("v1", filename.replace("_v2", "_v1"), 1, True),
               ("v2", "owner"): record("v2", filename, 2, True)}
    install_stubs(monkeypatch, records)
    form = {"messages": [
        {"role": "assistant", "files": [{"id": "v1"}]},
        {"role": "assistant", "files": [{"id": "v2"}]},
        {"role": "user", "content": prompt},
    ]}
    active = await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="owner"))
    assert active["id"] == "v2" and active["artifact_type"] == kind
    assert module.is_modification(
        prompt, kind, active.get("previous_user_texts"),
        active_work_product=active["active_work_product"],
    )


@pytest.mark.asyncio
async def test_cross_user_or_anonymous_artifact_is_not_resolved(monkeypatch):
    module = load_module(); records = {("secret", "owner"): record("secret", "Secret.docx", 1, True)}
    install_stubs(monkeypatch, records)
    form = {"messages": [{"role": "user", "content": "remove conclusion", "files": [{"id": "secret"}]}]}
    assert await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="stranger")) is None
    assert await module.resolve_active_artifact(form, {}, types.SimpleNamespace(id="")) is None
