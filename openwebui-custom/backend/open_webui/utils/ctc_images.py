"""CTC ARCH trusted image-edit dispatch and work-product attribution.

Explicit edits are sent to the authenticated AI Router image-edit endpoint.
Source images are resolved only through Open WebUI's owner-checked file API;
edited bytes are always uploaded as a new file and linked to the current chat
message. Provider credentials never enter this module or the browser.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

CTC_AI_ROUTER_BASE_URL = os.getenv("CTC_AI_ROUTER_BASE_URL", "").rstrip("/")
CTC_AI_ROUTER_API_KEY = os.getenv("CTC_AI_ROUTER_API_KEY", "")
CTC_AUTO_MODEL_ID = os.getenv("CTC_AUTO_MODEL_ID", "ctc-arch-auto")
CTC_IMAGE_EDIT_MAX_INPUT_BYTES = int(os.getenv("CTC_IMAGE_EDIT_MAX_INPUT_BYTES", str(20 * 1024 * 1024)))
CTC_IMAGE_EDIT_MAX_OUTPUT_BYTES = int(os.getenv("CTC_IMAGE_EDIT_MAX_OUTPUT_BYTES", str(25 * 1024 * 1024)))
IMAGE_EDIT_TIMEOUT_SECONDS = float(os.getenv("CTC_IMAGE_EDIT_TIMEOUT_SECONDS", "300"))
ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}
SAFE_INPUT_FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "HEIC", "AVIF", "GIF", "BMP", "TIFF"}
CTC_IMAGE_EDIT_MAX_PIXELS = int(os.getenv("CTC_IMAGE_EDIT_MAX_PIXELS", "50000000"))
LOCAL_FILE_RE = re.compile(r"^/api/v1/files/([^/?#]+)/content(?:[?#].*)?$")

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # The pinned runtime dependency is installed in the custom image.
    pass


def image_edit_feature_enabled() -> bool:
    return bool(CTC_AI_ROUTER_BASE_URL and CTC_AI_ROUTER_API_KEY)


def latest_user_text(messages: list[dict]) -> str:
    for message in reversed(messages or []):
        if message.get("role") != "user":
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return " ".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
            )
    return ""


def _is_image_file(file: dict) -> bool:
    return file.get("type") == "image" or str(file.get("content_type", "")).startswith("image/")


def collect_image_references(messages: list[dict], metadata_files: list[dict] | None = None) -> list[str]:
    """Return newest owner-scoped image references, preferring this request's upload."""
    refs: list[str] = []
    file_groups = [metadata_files or []]
    file_groups.extend(message.get("files", []) for message in reversed(messages or []))
    for files in file_groups:
        for file in reversed(files or []):
            if not isinstance(file, dict) or not _is_image_file(file):
                continue
            ref = file.get("url") or file.get("id")
            if isinstance(ref, str) and ref and ref not in refs:
                refs.append(ref)
    return refs


async def conversation_image_references(form_data: dict, metadata: dict, user: Any) -> list[str]:
    refs = collect_image_references(form_data.get("messages", []), metadata.get("files", []))
    chat_id = metadata.get("chat_id")
    if not chat_id:
        return refs
    try:
        from open_webui.models.chats import Chats
        from open_webui.utils.chat_id import is_saved_chat_id
        from open_webui.utils.misc import get_message_list

        if not is_saved_chat_id(chat_id):
            return refs
        chat = await Chats.get_chat_by_id_and_user_id(chat_id, user.id)
        if not chat:
            return refs
        history = chat.chat.get("history", {})
        stored = get_message_list(history.get("messages", {}), history.get("currentId"))
        for ref in collect_image_references(stored):
            if ref not in refs:
                refs.append(ref)
    except Exception as error:
        log.warning("Could not inspect image context (%s)", type(error).__name__)
    return refs


async def detect_image_operation(
    session_factory: Callable[[], Awaitable[Any]], form_data: dict, *, has_image: bool, internal: bool = False
) -> str | None:
    if (
        not image_edit_feature_enabled()
        or internal
        or form_data.get("model") != CTC_AUTO_MODEL_ID
    ):
        return None
    prompt = latest_user_text(form_data.get("messages", []))
    if not prompt.strip():
        return None
    try:
        import aiohttp

        session = await session_factory()
        async with session.post(
            f"{CTC_AI_ROUTER_BASE_URL}/modality",
            json={"prompt": prompt, "has_image": has_image},
            headers={"Authorization": f"Bearer {CTC_AI_ROUTER_API_KEY}"},
            timeout=aiohttp.ClientTimeout(total=3),
        ) as response:
            if response.status != 200:
                return None
            body = await response.json(content_type=None)
    except Exception as error:
        log.warning("CTC image operation detection failed (%s); using chat path", type(error).__name__)
        return None
    modality = body.get("modality") if isinstance(body, dict) else None
    return modality if modality in {"image_generation", "image_editing", "image_analysis"} else None


def local_file_id(reference: str) -> str | None:
    if not isinstance(reference, str):
        return None
    match = LOCAL_FILE_RE.fullmatch(reference)
    if match:
        return match.group(1)
    if "/" not in reference and "\\" not in reference and 0 < len(reference) <= 128:
        return reference
    return None


def _validated_model_name(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if value and len(value) <= 160 and value.isprintable() else None


def _validate_image(content: bytes, declared_type: str | None, max_bytes: int) -> tuple[str, str]:
    if not content or len(content) > max_bytes:
        raise RuntimeError("image payload is empty or too large")
    from PIL import Image

    try:
        with Image.open(io.BytesIO(content)) as image:
            image.verify()
            image_format = (image.format or "").upper()
    except Exception as error:
        raise RuntimeError("invalid image payload") from error
    formats = {"PNG": ("image/png", ".png"), "JPEG": ("image/jpeg", ".jpg"), "WEBP": ("image/webp", ".webp")}
    if image_format not in formats:
        raise RuntimeError("unsupported image format")
    detected_type, extension = formats[image_format]
    if declared_type and declared_type.split(";", 1)[0].lower() not in ALLOWED_IMAGE_TYPES:
        raise RuntimeError("unsupported image content type")
    return detected_type, extension


def _normalize_source_image(
    content: bytes, declared_type: str | None, max_bytes: int
) -> tuple[bytes, str, str]:
    """Decode a bounded trusted image and return edit-compatible PNG/JPEG bytes."""
    if not content or len(content) > max_bytes:
        raise RuntimeError("image payload is empty or too large")
    if declared_type:
        media_type = declared_type.split(";", 1)[0].lower()
        if media_type != "application/octet-stream" and not media_type.startswith("image/"):
            raise RuntimeError("unsupported image content type")

    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(content)) as image:
            image_format = (image.format or "").upper()
            if image_format not in SAFE_INPUT_FORMATS:
                raise RuntimeError("unsupported image format")
            image.load()
            if image.width <= 0 or image.height <= 0 or image.width * image.height > CTC_IMAGE_EDIT_MAX_PIXELS:
                raise RuntimeError("image dimensions are too large")
            orientation = image.getexif().get(274, 1)
            if image_format in {"JPEG", "PNG"} and orientation in (None, 1):
                output_type = "image/jpeg" if image_format == "JPEG" else "image/png"
                return content, output_type, ".jpg" if image_format == "JPEG" else ".png"

            normalized = ImageOps.exif_transpose(image)
            has_alpha = "A" in normalized.getbands() or (
                normalized.mode == "P" and "transparency" in normalized.info
            )
            output = io.BytesIO()
            if has_alpha:
                normalized.convert("RGBA").save(output, format="PNG", optimize=True)
                output_type, extension = "image/png", ".png"
            else:
                normalized.convert("RGB").save(output, format="JPEG", quality=95, optimize=True)
                output_type, extension = "image/jpeg", ".jpg"
    except RuntimeError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as error:
        raise RuntimeError("invalid image payload") from error

    normalized_bytes = output.getvalue()
    if not normalized_bytes or len(normalized_bytes) > max_bytes:
        raise RuntimeError("normalized image is empty or too large")
    return normalized_bytes, output_type, extension


async def request_image_edit(
    session_factory: Callable[[], Awaitable[Any]], *, prompt: str, source: bytes,
    source_filename: str, source_content_type: str, user_headers: dict[str, str]
) -> dict:
    import aiohttp

    source, source_content_type, source_extension = _normalize_source_image(
        source, source_content_type, CTC_IMAGE_EDIT_MAX_INPUT_BYTES
    )
    source_stem = os.path.splitext(os.path.basename(source_filename))[0] or "source"
    form = aiohttp.FormData()
    form.add_field("prompt", prompt)
    form.add_field(
        "image[]", source, filename=f"{source_stem[:100]}{source_extension}", content_type=source_content_type
    )
    session = await session_factory()
    async with session.post(
        f"{CTC_AI_ROUTER_BASE_URL}/images/edits",
        data=form,
        headers={"Authorization": f"Bearer {CTC_AI_ROUTER_API_KEY}", **user_headers},
        timeout=aiohttp.ClientTimeout(total=IMAGE_EDIT_TIMEOUT_SECONDS),
    ) as response:
        body = await response.json(content_type=None)
        if response.status != 200:
            raise RuntimeError(f"image edit service error {response.status}")
        model_used = _validated_model_name(response.headers.get("x-ctc-model-used"))
        model_alias = _validated_model_name(response.headers.get("x-ctc-model-alias"))
    try:
        encoded = body["data"][0]["b64_json"]
        output = base64.b64decode(encoded, validate=True)
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise RuntimeError("invalid image edit response") from error
    output_type, extension = _validate_image(output, None, CTC_IMAGE_EDIT_MAX_OUTPUT_BYTES)
    return {
        "content": output,
        "content_type": output_type,
        "extension": extension,
        "model_used": model_used,
        "model_alias": model_alias,
    }


def user_identity_headers(user: Any, chat_id: str | None) -> dict[str, str]:
    values = {
        "X-OpenWebUI-User-Id": getattr(user, "id", ""),
        "X-OpenWebUI-User-Name": getattr(user, "name", ""),
        "X-OpenWebUI-User-Email": getattr(user, "email", ""),
        "X-OpenWebUI-User-Role": getattr(user, "role", ""),
        "X-OpenWebUI-Chat-Id": chat_id or "",
    }
    return {key: str(value) for key, value in values.items() if value}


async def record_work_product_attribution(
    *, chats: Any, emitter: Callable[[dict], Awaitable[None]] | None,
    chat_id: str | None, message_id: str | None, user_id: str, model_used: str | None,
    work_product_type: str, metadata: dict | None = None,
) -> None:
    model_used = _validated_model_name(model_used)
    if not model_used or not chat_id or not message_id:
        return
    values = {"workProductModel": model_used, "workProductType": work_product_type}
    if metadata is not None:
        metadata["work_product_model"] = model_used
        metadata["work_product_type"] = work_product_type
    await chats.upsert_message_to_chat_by_id_and_message_id(chat_id, message_id, values)


async def chat_image_edit_handler(
    request: Any, form_data: dict, extra_params: dict, user: Any, source_reference: str
) -> dict:
    """Edit one owner-accessible image, upload a new version, and keep narration separate."""
    from open_webui.models.chats import Chats
    from open_webui.models.files import Files
    from open_webui.routers.files import get_file_content_by_id, upload_file_handler
    from open_webui.utils.misc import add_or_update_system_message
    from open_webui.utils.session_pool import get_session
    from starlette.datastructures import UploadFile
    from starlette.responses import FileResponse

    metadata = extra_params.get("__metadata__", {}) or {}
    chat_id, message_id = metadata.get("chat_id"), metadata.get("message_id")
    emitter = extra_params.get("__event_emitter__")
    source_id = local_file_id(source_reference)
    if not source_id:
        return form_data
    if emitter:
        await emitter({"type": "status", "data": {"description": "Editing image", "done": False}})
    try:
        source_record = await Files.get_file_by_id_and_user_id(source_id, user.id)
        if not source_record:
            raise RuntimeError("source image is unavailable")
        source_meta = source_record.meta if isinstance(source_record.meta, dict) else {}
        source_data = source_meta.get("data") if isinstance(source_meta.get("data"), dict) else source_meta
        source_marker = source_data.get("ctc_image", {}) if isinstance(source_data, dict) else {}
        version = int(source_marker.get("version", 1) or 1) + 1
        file_response = await get_file_content_by_id(source_id, user)
        if not isinstance(file_response, FileResponse):
            raise RuntimeError("source image is unavailable")
        source = await asyncio.to_thread(Path(file_response.path).read_bytes)
        source_name = os.path.basename(file_response.path)
        source_type = mimetypes.guess_type(source_name)[0] or "application/octet-stream"
        result = await request_image_edit(
            get_session,
            prompt=latest_user_text(form_data.get("messages", [])),
            source=source,
            source_filename=source_name,
            source_content_type=source_type,
            user_headers=user_identity_headers(user, chat_id),
        )
        filename = f"edited-image_v{version}{result['extension']}"
        upload = UploadFile(
            file=io.BytesIO(result["content"]), filename=filename,
            headers={"content-type": result["content_type"]},
        )
        execution_metadata = {
            "operation": "editing",
            "source_file_id": source_id,
            "model_alias": result.get("model_alias"),
            "model_used": result.get("model_used"),
            "version": version,
        }
        file_item = await upload_file_handler(
            request, file=upload,
            metadata={"chat_id": chat_id, "message_id": message_id, "ctc_image": execution_metadata},
            process=False, user=user,
        )
        if chat_id and message_id and file_item and file_item.id:
            await Chats.insert_chat_files(
                chat_id=chat_id, message_id=message_id, file_ids=[file_item.id], user_id=user.id
            )
        url = request.app.url_path_for("get_file_content_by_id", id=file_item.id)
        await record_work_product_attribution(
            chats=Chats, emitter=emitter, chat_id=chat_id, message_id=message_id,
            user_id=user.id, model_used=result.get("model_used"), work_product_type="image_editing",
            metadata=metadata,
        )
        if emitter:
            await emitter({"type": "status", "data": {"description": "Image edited", "done": True}})
            await emitter({"type": "files", "data": {"files": [{
                "type": "image", "id": file_item.id, "name": filename, "url": url,
                "size": len(result["content"]), "content_type": result["content_type"],
                "meta": {"ctc_image": execution_metadata},
            }]}})
        context = (
            "<context>The requested image edit is complete and the new image is attached to this message. "
            "The original image remains unchanged. Tell the user briefly that the edited version is ready.</context>"
        )
        log.info(json.dumps({
            "event": "ctc_image_edit_attached", "source_file_id": source_id,
            "edited_file_id": file_item.id, "chat_id": chat_id, "message_id": message_id,
            "user_id": user.id, "model_used": result.get("model_used"),
            "version": version,
        }))
    except Exception as error:
        reason = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        log.warning(json.dumps({"event": "ctc_image_edit_failed", "reason": reason, "chat_id": chat_id}))
        if emitter:
            await emitter({"type": "status", "data": {"description": "Could not edit the image", "done": True}})
        context = (
            f"<context>The requested image edit failed ({reason}). Apologise briefly and do not claim that an "
            "edited image was created.</context>"
        )
    form_data["messages"] = add_or_update_system_message(context, form_data["messages"])
    return form_data
