"""Owner-scoped active artifact resolution for CTC ARCH conversations."""
from __future__ import annotations

import os
import re
import logging
from typing import Any

LOCAL_FILE_RE = re.compile(r"^/api/v1/files/([^/?#]+)/content(?:[?#].*)?$")
TYPE_TERMS = {
    "image": re.compile(r"\b(image|photo|picture|render(?:ing)?|facade|interior|exterior|windows?|lighting|scene|realistic)\b", re.I),
    "docx": re.compile(r"\b(word|docx|document|report|section|paragraph|conclusion)\b|\.docx\b", re.I),
    "xlsx": re.compile(r"\b(excel|xlsx|workbook|spreadsheet|sheet|cells?|rows?|columns?|formula|rates?|values?)\b|\.xlsx\b", re.I),
    "pptx": re.compile(r"\b(powerpoint|pptx|presentation|deck|slides?)\b|\.pptx\b", re.I),
}
ANALYSIS = re.compile(r"\b(describe|summari[sz]e|analy[sz]e|review|inspect|explain|identify|what (?:is|does)|read)\b", re.I)
MUTATION = re.compile(r"\b(edit|update|change|modify|remove|delete|add|insert|replace|rewrite|revise|increase|decrease|adjust|apply|make|keep)\b", re.I)
REFERENTIAL = re.compile(r"\b(it|that|this|again|previous|latest|same|those|file|version)\b", re.I)
CONTINUATION = re.compile(r"\b(also|too)\b|\bas\s+well\b", re.I)
ARTIFACT_TARGET = re.compile(
    r"\b(part|title|introduction|date|table|heading|chapter|costs?|materials?|totals?|theme|layout)\b",
    re.I,
)
CONFIRMATION = re.compile(r"^\s*(?:go ahead|apply that|do it|yes(?:,? please)?|proceed)\s*[.!]?\s*$", re.I)
log = logging.getLogger(__name__)


def file_id(reference: str | None) -> str | None:
    if not isinstance(reference, str): return None
    match = LOCAL_FILE_RE.fullmatch(reference)
    if match: return match.group(1)
    return reference if "/" not in reference and "\\" not in reference and 0 < len(reference) <= 128 else None


def artifact_type(item: dict) -> str | None:
    name = str(item.get("name") or item.get("filename") or "").lower()
    content_type = str(item.get("content_type") or "").lower()
    meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    data = meta.get("data") if isinstance(meta.get("data"), dict) else meta
    marker = data.get("ctc_artifact") if isinstance(data, dict) else None
    if isinstance(marker, dict) and marker.get("artifact_type") in {"docx", "xlsx", "pptx"}:
        return marker["artifact_type"]
    if item.get("type") == "image" or content_type.startswith("image/") or any(name.endswith(x) for x in (".png", ".jpg", ".jpeg", ".webp")):
        return "image"
    for extension in ("docx", "xlsx", "pptx"):
        if name.endswith(f".{extension}"): return extension
    return None


def _refs(messages: list[dict], current_files: list[dict] | None = None) -> list[tuple[int, dict]]:
    found, seen = [], set()
    groups = [(0, current_files or [])]
    reversed_messages = list(reversed(messages or []))
    groups.extend(
        (0 if index == 0 and message.get("role") == "user" else 1, message.get("files", []))
        for index, message in enumerate(reversed_messages)
    )
    for priority, files in groups:
        for item in reversed(files or []):
            if not isinstance(item, dict): continue
            identifier = file_id(item.get("id") or item.get("url"))
            if identifier and identifier not in seen:
                found.append((priority, {**item, "id": identifier})); seen.add(identifier)
    return found


def infer_type(prompt: str) -> str | None:
    matches = [(match.start(), kind) for kind, pattern in TYPE_TERMS.items() if (match := pattern.search(prompt or ""))]
    return min(matches)[1] if matches else None


def is_modification(
    prompt: str, kind: str, previous_user_texts: list[str] | None = None, *, active_work_product: bool = False
) -> bool:
    text = " ".join((prompt or "").split())
    if not text or ANALYSIS.search(text): return False
    if CONFIRMATION.match(text):
        return any(MUTATION.search(previous) and not ANALYSIS.search(previous) for previous in (previous_user_texts or [])[-2:])
    if not MUTATION.search(text): return False
    explicit_type = infer_type(text)
    if explicit_type not in (None, kind): return False
    return bool(
        explicit_type == kind
        or REFERENTIAL.search(text)
        or (active_work_product and (CONTINUATION.search(text) or ARTIFACT_TARGET.search(text)))
    )


async def resolve_active_artifact(form_data: dict, metadata: dict, user: Any) -> dict | None:
    """Fail-open wrapper: continuity must never disrupt ordinary chat."""
    try:
        return await _resolve_active_artifact(form_data, metadata, user)
    except Exception as error:
        log.warning("CTC artifact continuity resolution failed (%s); using normal chat path", type(error).__name__)
        return None


async def _resolve_active_artifact(form_data: dict, metadata: dict, user: Any) -> dict | None:
    """Resolve a canonical owner-owned file; client ownership fields are ignored."""
    from open_webui.models.chats import Chats
    from open_webui.models.files import Files
    from open_webui.utils.chat_id import is_saved_chat_id
    from open_webui.utils.misc import get_message_list

    form_messages = form_data.get("messages", [])
    current = _refs(form_messages, metadata.get("files", []))
    context_messages = list(form_messages)
    chat_id = metadata.get("chat_id")
    if chat_id and is_saved_chat_id(chat_id):
        chat = await Chats.get_chat_by_id_and_user_id(chat_id, user.id)
        if chat:
            history = chat.chat.get("history", {})
            stored = get_message_list(history.get("messages", {}), history.get("currentId"))
            context_messages = stored
            current.extend((priority + 2, item) for priority, item in _refs(stored))

    canonical, seen = [], set()
    for priority, item in current:
        if item["id"] in seen: continue
        record = await Files.get_file_by_id_and_user_id(item["id"], user.id)
        if not record: continue
        meta = record.meta if isinstance(record.meta, dict) else {}
        candidate = {"id": record.id, "name": meta.get("name") or record.filename,
                     "content_type": meta.get("content_type"), "meta": meta,
                     "created_at": record.created_at or 0, "priority": priority}
        candidate["artifact_type"] = artifact_type(candidate)
        if candidate["artifact_type"]:
            data = meta.get("data") if isinstance(meta.get("data"), dict) else {}
            candidate["generated"] = bool(data.get("ctc_artifact") or data.get("ctc_image"))
            candidate["active_work_product"] = candidate["generated"] or priority == 0
            canonical.append(candidate); seen.add(record.id)
    if not canonical: return None

    prompt = next((m.get("content", "") for m in reversed(form_data.get("messages", [])) if m.get("role") == "user"), "")
    prompt = prompt if isinstance(prompt, str) else ""
    # Explicit canonical filename/stem wins, regardless of age.
    for candidate in canonical:
        name = candidate["name"]
        if name and (name.casefold() in prompt.casefold() or os.path.splitext(name)[0].casefold() in prompt.casefold()):
            candidate["resolution"] = "explicit_filename"
            candidate["previous_user_texts"] = previous_user_texts(context_messages, prompt)
            return candidate
    wanted = infer_type(prompt)
    compatible = [candidate for candidate in canonical if wanted is None or candidate["artifact_type"] == wanted]
    if not compatible: return None
    compatible.sort(key=lambda item: (item["priority"], 0 if item["generated"] else 1, -item["created_at"]))
    selected = compatible[0]
    selected["resolution"] = "current_attachment" if selected["priority"] == 0 else ("latest_generated" if selected["generated"] else "latest_uploaded")
    selected["previous_user_texts"] = previous_user_texts(context_messages, prompt)
    return selected


def previous_user_texts(messages: list[dict], current_prompt: str = "") -> list[str]:
    values = []
    for message in messages or []:
        if message.get("role") == "user" and isinstance(message.get("content"), str): values.append(message["content"])
    if values and current_prompt and values[-1].strip() == current_prompt.strip():
        return values[:-1]
    return values
