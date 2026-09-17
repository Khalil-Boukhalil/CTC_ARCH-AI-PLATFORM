"""CTC ARCH artifact service.

Endpoints (all internal, bearer-authenticated with the platform's internal key):

  GET  /health
  POST /v1/artifacts/intent    {"prompt": str}                    -> explicit artifact intent
  POST /v1/artifacts/generate  {"artifact_type"?: str, "messages": [...]}
        -> {"filename", "content_type", "size", "content_base64", "artifact_type", "title",
            "model_display_name", "attempts", "usage", "summary"}

The service never executes model-provided code, never accepts filenames or
paths from the model, and only ever calls the internal AI Router for model
output. File storage is the caller's responsibility (Open WebUI stores the
returned bytes through its own authenticated files API).
"""
from __future__ import annotations

import base64
import json
import logging
import secrets
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .builders import build
from .config import Settings
from .editing import apply_edit, inspect_artifact
from .filenames import build_filename, build_versioned_filename, is_safe_filename
from .intent import detect_artifact_intent
from .router_client import BudgetBlocked, RouterSpecClient, RouterUnavailable, SpecificationError
from .schema import ARTIFACT_TYPES, CONTENT_TYPES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ctc_arch.artifacts")
settings = Settings.from_environment()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = settings
    app.state.spec_client = RouterSpecClient(settings)
    yield
    await app.state.spec_client.close()


app = FastAPI(title="CTC-ARCH Artifact Service", version="1.0.0", lifespan=lifespan)


def is_authorized(request: Request) -> bool:
    expected = request.app.state.settings.internal_api_key
    scheme, separator, supplied = request.headers.get("authorization", "").partition(" ")
    return bool(expected and separator and scheme.lower() == "bearer" and secrets.compare_digest(supplied, expected))


def _unauthorized() -> JSONResponse:
    return JSONResponse(status_code=401, content={"error": {"message": "Unauthorized", "type": "authentication_error"}})


def _bad_request(message: str, kind: str = "invalid_request") -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": {"message": message, "type": kind}})


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "ctc-arch-artifact-service"}


@app.post("/v1/artifacts/intent")
async def artifact_intent(request: Request):
    if not is_authorized(request):
        return _unauthorized()
    try:
        payload = await request.json()
    except ValueError:
        return _bad_request("Request body must be valid JSON")
    prompt = payload.get("prompt") if isinstance(payload, dict) else None
    if not isinstance(prompt, str):
        return _bad_request("prompt must be a string")
    return detect_artifact_intent(prompt).as_dict()


def summarize(spec) -> dict:
    if spec.artifact_type == "docx":
        return {"blocks": len(spec.blocks), "tables": sum(block.type == "table" for block in spec.blocks)}
    if spec.artifact_type == "xlsx":
        return {"sheets": [{"name": sheet.name, "rows": len(sheet.rows), "columns": len(sheet.columns)} for sheet in spec.sheets]}
    return {"slides": len(spec.slides)}


@app.post("/v1/artifacts/generate")
async def artifact_generate(request: Request):
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    if not is_authorized(request):
        return _unauthorized()
    try:
        payload = await request.json()
    except ValueError:
        return _bad_request("Request body must be valid JSON")
    if not isinstance(payload, dict):
        return _bad_request("Request body must be a JSON object")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        return _bad_request("messages must be a non-empty list")
    latest = next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user"), None)
    prompt = latest.get("content") if latest else None
    if isinstance(prompt, list):
        prompt = " ".join(str(part.get("text", "")) for part in prompt if isinstance(part, dict))
    if not isinstance(prompt, str) or not prompt.strip():
        return _bad_request("the latest user message must contain text")

    artifact_type = payload.get("artifact_type")
    if artifact_type is None:
        intent = detect_artifact_intent(prompt)
        if not intent.artifact:
            return _bad_request("no explicit artifact request detected", "no_artifact_intent")
        artifact_type = intent.artifact_type
    if artifact_type not in ARTIFACT_TYPES:
        return _bad_request("artifact_type must be one of docx, xlsx, pptx")

    user_headers = {key: value for key, value in request.headers.items() if key.lower().startswith("x-openwebui-") or key.lower() == "x-request-id"}
    client: RouterSpecClient = request.app.state.spec_client
    try:
        result = await client.plan(artifact_type=artifact_type, messages=messages, user_headers=user_headers)
    except SpecificationError as error:
        logger.warning(json.dumps({"event": "artifact_spec_invalid", "request_id": request_id, "artifact_type": artifact_type,
                                   "attempts": error.attempts, "errors": error.last_errors[:600]}))
        return JSONResponse(status_code=422, content={"error": {"message": "The model did not return a valid artifact specification",
                                                                "type": "invalid_specification", "attempts": error.attempts}})
    except BudgetBlocked as error:
        logger.warning(json.dumps({"event": "artifact_budget_blocked", "request_id": request_id}))
        return JSONResponse(status_code=error.status_code, content=error.body)
    except RouterUnavailable as error:
        logger.warning(json.dumps({"event": "artifact_router_unavailable", "request_id": request_id, "error": str(error)}))
        return JSONResponse(status_code=502, content={"error": {"message": "AI Router unavailable", "type": "upstream_error"}})

    spec = result.envelope.spec
    try:
        content = build(spec)
    except Exception as error:  # rendering bug or library limit; never leak internals
        logger.exception("artifact rendering failed")
        return JSONResponse(status_code=500, content={"error": {"message": "Artifact rendering failed", "type": "render_error",
                                                                "detail_type": type(error).__name__}})
    max_bytes = request.app.state.settings.max_artifact_bytes
    if len(content) > max_bytes:
        return JSONResponse(status_code=413, content={"error": {"message": "Generated artifact exceeds the size limit", "type": "artifact_too_large"}})

    filename = build_filename(spec.title, artifact_type)
    assert is_safe_filename(filename)
    logger.info(json.dumps({
        "event": "artifact_generated", "request_id": request_id, "artifact_type": artifact_type,
        "filename": filename, "bytes": len(content), "attempts": result.attempts,
        "model_display_name": result.model_display_name, "usage": result.usage,
        "summary": summarize(spec), "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "user_id": request.headers.get("x-openwebui-user-id"),
    }))
    return {
        "artifact_type": artifact_type,
        "filename": filename,
        "content_type": CONTENT_TYPES[artifact_type],
        "size": len(content),
        "content_base64": base64.b64encode(content).decode("ascii"),
        "title": spec.title,
        "model_display_name": result.model_display_name,
        "attempts": result.attempts,
        "usage": result.usage,
        "summary": summarize(spec),
    }


@app.post("/v1/artifacts/edit")
async def artifact_edit(request: Request):
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    if not is_authorized(request):
        return _unauthorized()
    try:
        payload = await request.json()
    except ValueError:
        return _bad_request("Request body must be valid JSON")
    if not isinstance(payload, dict):
        return _bad_request("Request body must be a JSON object")
    artifact_type = payload.get("artifact_type")
    if artifact_type not in ARTIFACT_TYPES:
        return _bad_request("artifact_type must be one of docx, xlsx, pptx")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        return _bad_request("messages must be a non-empty list")
    try:
        source = base64.b64decode(payload.get("source_base64", ""), validate=True)
    except (ValueError, TypeError):
        return _bad_request("source_base64 is invalid")
    if not source or len(source) > request.app.state.settings.max_artifact_bytes or source[:2] != b"PK":
        return _bad_request("source artifact is invalid")
    version = payload.get("version", 2)
    if not isinstance(version, int) or not 2 <= version <= 999:
        return _bad_request("version must be between 2 and 999")
    try:
        inventory = inspect_artifact(source, artifact_type)
    except Exception as error:
        return _bad_request("source artifact could not be parsed", f"invalid_{artifact_type}")
    user_headers = {key: value for key, value in request.headers.items()
                    if key.lower().startswith("x-openwebui-") or key.lower() == "x-request-id"}
    client: RouterSpecClient = request.app.state.spec_client
    try:
        plan, model_display_name, usage, attempts = await client.plan_edit(
            artifact_type=artifact_type, inventory=inventory, messages=messages, user_headers=user_headers
        )
        content = apply_edit(source, plan)
        # Parse the result again before returning it.
        result_inventory = inspect_artifact(content, artifact_type)
    except SpecificationError as error:
        return JSONResponse(status_code=422, content={"error": {"message": "The model did not return a valid edit plan",
                                                                 "type": "invalid_edit_plan", "attempts": error.attempts}})
    except BudgetBlocked as error:
        return JSONResponse(status_code=error.status_code, content=error.body)
    except RouterUnavailable:
        return JSONResponse(status_code=502, content={"error": {"message": "AI Router unavailable", "type": "upstream_error"}})
    except Exception as error:
        logger.warning(json.dumps({"event": "artifact_edit_rejected", "request_id": request_id,
                                   "artifact_type": artifact_type, "error": type(error).__name__}))
        return JSONResponse(status_code=422, content={"error": {"message": "Artifact edit could not be applied",
                                                                 "type": "edit_application_error"}})
    if len(content) > request.app.state.settings.max_artifact_bytes:
        return JSONResponse(status_code=413, content={"error": {"message": "Edited artifact exceeds the size limit",
                                                                 "type": "artifact_too_large"}})
    filename = build_versioned_filename(payload.get("source_filename", "artifact"), artifact_type, version)
    logger.info(json.dumps({"event": "artifact_edited", "request_id": request_id, "artifact_type": artifact_type,
                            "filename": filename, "bytes": len(content), "version": version,
                            "model_display_name": model_display_name, "usage": usage,
                            "operations": len(plan.operations), "latency_ms": round((time.perf_counter()-started)*1000, 2),
                            "user_id": request.headers.get("x-openwebui-user-id")}))
    summary = ({"blocks": len(result_inventory.get("paragraphs", [])), "tables": len(result_inventory.get("tables", []))}
               if artifact_type == "docx" else
               {"sheets": [{"name": sheet["name"], "rows": sheet["max_row"], "columns": sheet["max_column"]}
                           for sheet in result_inventory["sheets"]]}
               if artifact_type == "xlsx" else {"slides": len(result_inventory["slides"])})
    return {"artifact_type": artifact_type, "filename": filename, "content_type": CONTENT_TYPES[artifact_type],
            "size": len(content), "content_base64": base64.b64encode(content).decode("ascii"),
            "model_display_name": model_display_name, "attempts": attempts, "usage": usage,
            "summary": summary, "version": version, "operation_count": len(plan.operations)}
