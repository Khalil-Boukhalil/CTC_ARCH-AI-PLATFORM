import logging
import json
import secrets
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .budget import (
    KIND_ARTIFACT,
    KIND_CHAT,
    KIND_IMAGE_EDIT,
    KIND_IMAGE_GENERATION,
    Admission,
    BudgetGuard,
    blocked_response,
)
from .config import Settings
from .decision_logging import log_artifact_request, log_decision, log_image_request
from .executor import LiteLLMExecutor, UpstreamModelsFailed
from .modality import classify_modality
from .response_metadata import add_model_metadata, add_model_metadata_to_sse
from .service import (
    ImageGenerationRequiresImageEndpoint,
    RoutingService,
    extract_latest_user_prompt,
)


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
settings = Settings.from_environment()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = settings
    app.state.routing_service = RoutingService(settings)
    app.state.executor = LiteLLMExecutor(settings)
    app.state.budget_guard = BudgetGuard.from_environment()
    yield
    await app.state.executor.close()
    await app.state.budget_guard.close()


app = FastAPI(title="CTC-ARCH AI Router", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "ctc-arch-ai-router"}


def _unauthorized() -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"error": {"message": "Unauthorized", "type": "authentication_error"}},
    )


def model_list(request: Request) -> Response:
    if not is_internal_request_authorized(request):
        return _unauthorized()
    model_name = request.app.state.settings.public_model_name
    return JSONResponse(content={
        "object": "list",
        "data": [
            {
                "id": model_name,
                "object": "model",
                "created": 0,
                "owned_by": "ctc-arch",
            }
        ],
    })


app.add_api_route("/models", model_list, methods=["GET"])
app.add_api_route("/v1/models", model_list, methods=["GET"])


def is_internal_request_authorized(request: Request) -> bool:
    expected = request.app.state.settings.router_internal_api_key
    authorization = request.headers.get("authorization", "")
    scheme, separator, supplied = authorization.partition(" ")
    return bool(
        expected
        and separator
        and scheme.lower() == "bearer"
        and secrets.compare_digest(supplied, expected)
    )


async def modality(request: Request) -> Response:
    if not is_internal_request_authorized(request):
        return JSONResponse(
            status_code=401,
            content={"error": {"message": "Unauthorized", "type": "authentication_error"}},
        )
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "Request body must be valid JSON"}},
        )

    prompt = payload.get("prompt") if isinstance(payload, dict) else None
    if not isinstance(prompt, str):
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "prompt must be a string"}},
        )
    classification = classify_modality(
        prompt, has_image=payload.get("has_image") is True
    )
    return JSONResponse(
        content={
            "modality": classification.modality.value,
            "reason": classification.reason,
        }
    )


app.add_api_route("/modality", modality, methods=["POST"])
app.add_api_route("/v1/modality", modality, methods=["POST"])


async def _admit_paid_request(
    request: Request, *, kind: str, models: tuple[str | None, ...], request_id: str
) -> Admission:
    """Budget admission before any paid provider call (see router/budget.py)."""
    guard = getattr(request.app.state, "budget_guard", None)
    if guard is None:
        return Admission(allowed=True)
    return await guard.admit(
        headers=request.headers, kind=kind, models=models, request_id=request_id
    )


async def _complete_paid_request(
    request: Request, admission: Admission, *, success: bool, cost_usd: float | None = None
) -> None:
    guard = getattr(request.app.state, "budget_guard", None)
    if guard is not None:
        await guard.complete(admission, success=success, cost_usd=cost_usd)


def _call_id_kwargs(admission: Admission) -> dict:
    return {"call_id": admission.call_id} if admission.call_id else {}


def _decision_payload(decision) -> dict:
    return {
        "modality": decision.modality.value,
        "category": decision.category.value,
        "category_confidence": decision.category_confidence,
        "complexity": decision.complexity,
        "dynamic_weights": decision.dynamic_weights,
        "candidates": list(decision.candidates),
        "selected_model": decision.selected_model,
        "fallback_model": decision.fallback_model,
        "reason": decision.reason,
        "evidence_basis": decision.evidence_basis,
        "evidence_sample_size": decision.evidence_sample_size,
        "evidence_confidence": decision.evidence_confidence,
        "specialist_override": decision.specialist_override,
        "router_version": decision.router_version,
        "policy_version": decision.policy_version,
        "score_margin": decision.score_margin,
        "modality_guard": decision.modality_guard,
    }


async def routing_preview(request: Request) -> Response:
    """Internal, metadata-only decision inspection; it never calls a model."""
    if not is_internal_request_authorized(request):
        return JSONResponse(
            status_code=401,
            content={"error": {"message": "Unauthorized", "type": "authentication_error"}},
        )
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(status_code=400, content={"error": {"message": "Invalid JSON"}})
    messages = payload.get("messages")
    if not isinstance(messages, list):
        prompt = payload.get("prompt")
        if not isinstance(prompt, str):
            return JSONResponse(
                status_code=400,
                content={"error": {"message": "prompt or messages is required"}},
            )
        messages = [{"role": "user", "content": prompt}]
    prompt = extract_latest_user_prompt(messages)
    try:
        decision = request.app.state.routing_service.preview(
            prompt, messages=messages, payload=payload
        )
    except ImageGenerationRequiresImageEndpoint as error:
        return JSONResponse(status_code=400, content={"error": {"message": str(error)}})
    return JSONResponse(content=_decision_payload(decision))


app.add_api_route("/routing/preview", routing_preview, methods=["POST"])
app.add_api_route("/v1/routing/preview", routing_preview, methods=["POST"])


async def image_generations(request: Request) -> Response:
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    if not is_internal_request_authorized(request):
        return JSONResponse(
            status_code=401,
            content={"error": {"message": "Unauthorized", "type": "authentication_error"}},
        )
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "Request body must be valid JSON"}},
        )
    prompt = payload.get("prompt") if isinstance(payload, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "prompt must be a non-empty string"}},
        )

    settings = request.app.state.settings
    admission = await _admit_paid_request(
        request, kind=KIND_IMAGE_GENERATION, models=(settings.image_model,), request_id=request_id
    )
    if not admission.allowed:
        return blocked_response(admission)
    try:
        result = await request.app.state.executor.execute_image(
            payload=payload,
            incoming_headers=dict(request.headers),
            **_call_id_kwargs(admission),
        )
    except (httpx.TimeoutException, httpx.RequestError) as error:
        await _complete_paid_request(request, admission, success=False)
        # Network failures are normalized; provider HTTP errors are returned below.
        log_image_request(
            request_id=request_id,
            user_id=request.headers.get("x-openwebui-user-id"),
            model=settings.image_model,
            provider=settings.image_provider,
            success=False,
            status_code=502,
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_characters=len(prompt),
            error=type(error).__name__,
        )
        return JSONResponse(
            status_code=502,
            content={"error": {"message": "Image provider unavailable", "type": "upstream_error"}},
        )

    response_headers = {
        key: value
        for key, value in result.response.headers.items()
        if key.lower() in {"content-type", "cache-control", "x-request-id"}
    }
    execution_model, response_cost = _image_execution_metadata(
        result.response, settings, result.final_model
    )
    response_headers["x-ctc-model-alias"] = result.final_model
    if execution_model:
        response_headers["x-ctc-model-used"] = execution_model
    body = result.response.content
    status_code = result.response.status_code
    await result.response.aclose()
    await _complete_paid_request(
        request, admission, success=200 <= status_code < 300, cost_usd=response_cost
    )
    log_image_request(
        request_id=request_id,
        user_id=request.headers.get("x-openwebui-user-id"),
        model=result.final_model,
        provider=settings.image_provider,
        success=200 <= status_code < 300,
        status_code=status_code,
        latency_ms=(time.perf_counter() - started) * 1000,
        prompt_characters=len(prompt),
        provider_model=execution_model,
        cost_usd=response_cost,
        error=None if 200 <= status_code < 300 else "upstream_http_error",
    )
    return Response(content=body, status_code=status_code, headers=response_headers)


app.add_api_route("/images/generations", image_generations, methods=["POST"])
app.add_api_route("/v1/images/generations", image_generations, methods=["POST"])


def _clean_header_value(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 160 or not value.isprintable():
        return None
    return value


def _image_execution_metadata(
    response: httpx.Response, settings: Settings, final_model: str
) -> tuple[str | None, float | None]:
    """Return safe model/cost metadata from the trusted LiteLLM response."""
    model = _clean_header_value(response.headers.get("x-litellm-model-name"))
    if not model:
        model = settings.model_display_name(final_model) or final_model
    raw_cost = response.headers.get("x-litellm-response-cost")
    try:
        cost = float(raw_cost) if raw_cost is not None else None
    except ValueError:
        cost = None
    return model, cost


async def image_edits(request: Request) -> Response:
    """Authenticated multipart proxy for non-destructive image editing."""
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    if not is_internal_request_authorized(request):
        return JSONResponse(
            status_code=401,
            content={"error": {"message": "Unauthorized", "type": "authentication_error"}},
        )

    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data;"):
        return JSONResponse(
            status_code=415,
            content={"error": {"message": "Image edits require multipart/form-data"}},
        )
    settings = request.app.state.settings
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > settings.image_edit_max_bytes:
                return JSONResponse(status_code=413, content={"error": {"message": "Image edit payload is too large"}})
        except ValueError:
            return JSONResponse(status_code=400, content={"error": {"message": "Invalid content length"}})
    body = await request.body()
    if not body or len(body) > settings.image_edit_max_bytes:
        return JSONResponse(status_code=413, content={"error": {"message": "Image edit payload is empty or too large"}})

    admission = await _admit_paid_request(
        request, kind=KIND_IMAGE_EDIT, models=(settings.image_model,), request_id=request_id
    )
    if not admission.allowed:
        return blocked_response(admission)
    try:
        result = await request.app.state.executor.execute_image_edit(
            multipart_body=body,
            content_type=content_type,
            incoming_headers=dict(request.headers),
            **_call_id_kwargs(admission),
        )
    except (httpx.TimeoutException, httpx.RequestError) as error:
        await _complete_paid_request(request, admission, success=False)
        log_image_request(
            request_id=request_id,
            user_id=request.headers.get("x-openwebui-user-id"),
            model=settings.image_model,
            provider=settings.image_provider,
            success=False,
            status_code=502,
            latency_ms=(time.perf_counter() - started) * 1000,
            prompt_characters=0,
            operation="editing",
            error=type(error).__name__,
        )
        return JSONResponse(
            status_code=502,
            content={"error": {"message": "Image provider unavailable", "type": "upstream_error"}},
        )

    response_headers = {
        key: value
        for key, value in result.response.headers.items()
        if key.lower() in {"content-type", "cache-control", "x-request-id"}
    }
    execution_model, response_cost = _image_execution_metadata(
        result.response, settings, result.final_model
    )
    response_headers["x-ctc-model-alias"] = result.final_model
    if execution_model:
        response_headers["x-ctc-model-used"] = execution_model
    response_body = result.response.content
    status_code = result.response.status_code
    await result.response.aclose()
    await _complete_paid_request(
        request, admission, success=200 <= status_code < 300, cost_usd=response_cost
    )
    log_image_request(
        request_id=request_id,
        user_id=request.headers.get("x-openwebui-user-id"),
        model=result.final_model,
        provider=settings.image_provider,
        success=200 <= status_code < 300,
        status_code=status_code,
        latency_ms=(time.perf_counter() - started) * 1000,
        prompt_characters=0,
        operation="editing",
        provider_model=execution_model,
        cost_usd=response_cost,
        error=None if 200 <= status_code < 300 else "upstream_http_error",
    )
    return Response(content=response_body, status_code=status_code, headers=response_headers)


app.add_api_route("/images/edits", image_edits, methods=["POST"])
app.add_api_route("/v1/images/edits", image_edits, methods=["POST"])


async def artifact_completions(request: Request) -> Response:
    """Internal specialist path for DOCX/XLSX/PPTX planning only."""
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    if not is_internal_request_authorized(request):
        return JSONResponse(status_code=401, content={"error": {"message": "Unauthorized", "type": "authentication_error"}})
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(status_code=400, content={"error": {"message": "Request body must be valid JSON"}})
    if not isinstance(payload.get("messages"), list) or payload.get("stream") is True:
        return JSONResponse(status_code=400, content={"error": {"message": "messages must be a list and stream must be false"}})
    admission = await _admit_paid_request(
        request, kind=KIND_ARTIFACT, models=(request.app.state.settings.artifact_model,),
        request_id=request_id,
    )
    if not admission.allowed:
        return blocked_response(admission)
    try:
        result = await request.app.state.executor.execute_artifact(
            payload=payload, incoming_headers=dict(request.headers), **_call_id_kwargs(admission)
        )
    except (httpx.TimeoutException, httpx.RequestError) as error:
        await _complete_paid_request(request, admission, success=False)
        log_artifact_request(request_id=request_id, user_id=request.headers.get("x-openwebui-user-id"),
                             model=request.app.state.settings.artifact_model, success=False, status_code=502,
                             latency_ms=(time.perf_counter() - started) * 1000)
        return JSONResponse(status_code=502, content={"error": {"message": "Artifact planning model unavailable", "type": type(error).__name__}})
    raw_body = result.response.content
    status_code = result.response.status_code
    token_usage = None
    provider_model = None
    try:
        upstream_payload = json.loads(raw_body)
        if isinstance(upstream_payload, dict):
            token_usage = upstream_payload.get("usage")
            provider_model = upstream_payload.get("model")
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    raw_cost = result.response.headers.get("x-litellm-response-cost")
    try:
        cost_usd = float(raw_cost) if raw_cost is not None else None
    except ValueError:
        cost_usd = None
    provider = result.response.headers.get("x-litellm-provider")
    headers = {key: value for key, value in result.response.headers.items()
               if key.lower() in {"content-type", "cache-control", "x-request-id"}}
    display_name = request.app.state.settings.model_display_name(result.final_model)
    body = add_model_metadata(raw_body, display_name) if 200 <= status_code < 300 else raw_body
    await result.response.aclose()
    await _complete_paid_request(
        request, admission, success=200 <= status_code < 300, cost_usd=cost_usd
    )
    log_artifact_request(request_id=request_id, user_id=request.headers.get("x-openwebui-user-id"),
                         model=result.final_model, success=200 <= status_code < 300, status_code=status_code,
                         latency_ms=(time.perf_counter() - started) * 1000,
                         token_usage=token_usage if isinstance(token_usage, dict) else None,
                         cost_usd=cost_usd, provider=provider,
                         provider_model=provider_model if isinstance(provider_model, str) else None)
    return Response(content=body, status_code=status_code, headers=headers)


app.add_api_route("/artifacts/completions", artifact_completions, methods=["POST"])
app.add_api_route("/v1/artifacts/completions", artifact_completions, methods=["POST"])


async def chat_completions(request: Request) -> Response:
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    # Only trusted CTC ARCH services hold the internal key. This is what makes
    # the X-OpenWebUI-User-* identity headers (attribution and budgets) trustworthy.
    if not is_internal_request_authorized(request):
        return _unauthorized()
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "Request body must be valid JSON"}},
        )

    messages = payload.get("messages")
    if not isinstance(messages, list):
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "messages must be a list"}},
        )

    prompt = extract_latest_user_prompt(messages)
    try:
        decision = request.app.state.routing_service.decide(
            prompt, messages=messages, payload=payload
        )
    except ImageGenerationRequiresImageEndpoint as error:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": str(error), "type": "modality_error"}},
        )
    # Router V2 has already decided; the budget can only allow or block that
    # decision. One admission covers the selected model and its fallback.
    admission = await _admit_paid_request(
        request,
        kind=KIND_CHAT,
        models=(decision.selected_model, decision.fallback_model),
        request_id=request_id,
    )
    if not admission.allowed:
        return blocked_response(admission)
    try:
        result = await request.app.state.executor.execute(
            payload=payload,
            incoming_headers=dict(request.headers),
            decision=decision,
            request_id=request_id,
            **_call_id_kwargs(admission),
        )
    except UpstreamModelsFailed as error:
        await _complete_paid_request(request, admission, success=False)
        log_decision(
            request_id=request_id,
            decision=decision,
            fallback_used=True,
            final_model=None,
            success=False,
            latency_ms=(time.perf_counter() - started) * 1000,
            error=str(error),
        )
        return JSONResponse(
            status_code=502,
            content={
                "error": {
                    "message": "Both the selected model and fallback model failed",
                    "type": "upstream_model_error",
                }
            },
        )

    response_headers = {
        key: value
        for key, value in result.response.headers.items()
        if key.lower() in {"content-type", "cache-control", "x-request-id"}
    }
    display_name = request.app.state.settings.model_display_name(result.final_model)

    if payload.get("stream") is True:
        async def stream_body():
            success = False
            error_name = None
            try:
                async for chunk in add_model_metadata_to_sse(
                    result.response.aiter_raw(), display_name
                ):
                    yield chunk
                success = True
            except Exception as error:  # Response bytes may already be sent.
                error_name = type(error).__name__
                raise
            finally:
                await result.response.aclose()
                # Streaming cost arrives later via LiteLLM's spend row; the hold
                # keeps counting until that row links to this call id.
                await _complete_paid_request(request, admission, success=success)
                log_decision(
                    request_id=request_id,
                    decision=decision,
                    fallback_used=result.fallback_used,
                    final_model=result.final_model,
                    success=success,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error=error_name,
                )

        return StreamingResponse(
            stream_body(),
            status_code=result.response.status_code,
            headers=response_headers,
            media_type="text/event-stream",
        )

    raw_body = result.response.content
    token_usage = None
    provider_model = None
    try:
        upstream_payload = json.loads(raw_body)
        if isinstance(upstream_payload, dict):
            token_usage = upstream_payload.get("usage")
            provider_model = upstream_payload.get("model")
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    raw_cost = result.response.headers.get("x-litellm-response-cost")
    try:
        cost_usd = float(raw_cost) if raw_cost is not None else None
    except ValueError:
        cost_usd = None
    provider = result.response.headers.get("x-litellm-provider")
    body = add_model_metadata(raw_body, display_name)
    await result.response.aclose()
    await _complete_paid_request(request, admission, success=True, cost_usd=cost_usd)
    log_decision(
        request_id=request_id,
        decision=decision,
        fallback_used=result.fallback_used,
        final_model=result.final_model,
        success=True,
        latency_ms=(time.perf_counter() - started) * 1000,
        token_usage=token_usage if isinstance(token_usage, dict) else None,
        cost_usd=cost_usd,
        provider=provider,
        provider_model=provider_model if isinstance(provider_model, str) else None,
    )
    return Response(
        content=body,
        status_code=result.response.status_code,
        headers=response_headers,
    )


app.add_api_route("/chat/completions", chat_completions, methods=["POST"])
app.add_api_route("/v1/chat/completions", chat_completions, methods=["POST"])
