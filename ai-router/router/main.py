import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .config import Settings
from .decision_logging import log_decision
from .executor import LiteLLMExecutor, UpstreamModelsFailed
from .service import RoutingService, extract_latest_user_prompt


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
settings = Settings.from_environment()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = settings
    app.state.routing_service = RoutingService(settings)
    app.state.executor = LiteLLMExecutor(settings)
    yield
    await app.state.executor.close()


app = FastAPI(title="CTC-ARCH AI Router", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "ctc-arch-ai-router"}


def model_list(request: Request) -> dict:
    model_name = request.app.state.settings.public_model_name
    return {
        "object": "list",
        "data": [
            {
                "id": model_name,
                "object": "model",
                "created": 0,
                "owned_by": "ctc-arch",
            }
        ],
    }


app.add_api_route("/models", model_list, methods=["GET"])
app.add_api_route("/v1/models", model_list, methods=["GET"])


async def chat_completions(request: Request) -> Response:
    started = time.perf_counter()
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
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
    decision = request.app.state.routing_service.decide(prompt)
    try:
        result = await request.app.state.executor.execute(
            payload=payload,
            incoming_headers=dict(request.headers),
            decision=decision,
            request_id=request_id,
        )
    except UpstreamModelsFailed as error:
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

    if payload.get("stream") is True:
        async def stream_body():
            success = False
            error_name = None
            try:
                async for chunk in result.response.aiter_raw():
                    yield chunk
                success = True
            except Exception as error:  # Response bytes may already be sent.
                error_name = type(error).__name__
                raise
            finally:
                await result.response.aclose()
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

    body = result.response.content
    await result.response.aclose()
    log_decision(
        request_id=request_id,
        decision=decision,
        fallback_used=result.fallback_used,
        final_model=result.final_model,
        success=True,
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    return Response(
        content=body,
        status_code=result.response.status_code,
        headers=response_headers,
    )


app.add_api_route("/chat/completions", chat_completions, methods=["POST"])
app.add_api_route("/v1/chat/completions", chat_completions, methods=["POST"])

