"""Service-to-service authentication and trusted identity propagation."""
import json
from types import SimpleNamespace

import httpx
import pytest
from starlette.requests import Request

from router.config import Settings
from router.executor import LITELLM_CONTROL_FIELDS, LiteLLMExecutor
from router.main import (
    artifact_completions,
    chat_completions,
    image_edits,
    image_generations,
    modality,
    model_list,
    routing_preview,
)
from router.service import RoutingService


INTERNAL_KEY = "internal-service-key"
UPSTREAM_KEY = "litellm-upstream-key"


def build_app():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"id": "x", "choices": [{"message": {"role": "assistant", "content": "ok"}}]})

    settings = Settings(router_internal_api_key=INTERNAL_KEY, litellm_api_key=UPSTREAM_KEY,
                        litellm_base_url="http://litellm.test/v1", small_model="ctc-openai", strong_model="ctc-openai")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    state = SimpleNamespace(settings=settings, routing_service=RoutingService(settings),
                            executor=LiteLLMExecutor(settings, client=client))
    return SimpleNamespace(state=state), calls


def make_request(app, path, body, *, authorization=None, extra_headers=(), method="POST"):
    headers = [(b"content-type", b"application/json")]
    if authorization is not None:
        headers.append((b"authorization", authorization.encode()))
    headers.extend((name.encode(), value.encode()) for name, value in extra_headers)
    raw = json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": method, "path": path, "headers": headers, "app": app}, receive)


CHAT = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "hello"}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("authorization", [None, "", "Bearer wrong-key", f"Basic {INTERNAL_KEY}", INTERNAL_KEY, "Bearer "])
async def test_every_protected_endpoint_rejects_missing_or_wrong_internal_key(authorization):
    app, calls = build_app()
    endpoints = [
        (chat_completions, "/v1/chat/completions", CHAT),
        (image_generations, "/v1/images/generations", {"prompt": "x"}),
        (artifact_completions, "/v1/artifacts/completions", {"messages": []}),
        (modality, "/v1/modality", {"prompt": "x"}),
        (routing_preview, "/v1/routing/preview", {"prompt": "x"}),
    ]
    for handler, path, body in endpoints:
        response = await handler(make_request(app, path, body, authorization=authorization))
        assert response.status_code == 401, path
    edit_request = make_request(app, "/v1/images/edits", {}, authorization=authorization)
    assert (await image_edits(edit_request)).status_code == 401
    models = model_list(make_request(app, "/v1/models", {}, authorization=authorization, method="GET"))
    assert models.status_code == 401
    assert calls == []


@pytest.mark.asyncio
async def test_router_refuses_everything_when_no_internal_key_is_configured():
    app, calls = build_app()
    app.state.settings = Settings(router_internal_api_key="", litellm_base_url="http://litellm.test/v1")
    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT, authorization="Bearer "))
    assert response.status_code == 401 and calls == []


@pytest.mark.asyncio
async def test_trusted_caller_is_served_with_router_credential_and_sanitized_body():
    app, calls = build_app()
    body = {**CHAT, "user": "someone-else", "metadata": {"user_api_key_user_id": "victim"},
            "litellm_metadata": {"tags": ["x"]}, "fallbacks": ["ctc-claude-opus"], "api_base": "http://evil",
            "api_key": "stolen", "mock_response": "free", "temperature": 0.2}
    request = make_request(app, "/v1/chat/completions", body, authorization=f"Bearer {INTERNAL_KEY}",
                           extra_headers=[("x-openwebui-user-id", "employee-a"), ("x-litellm-call-id", "forged")])
    response = await chat_completions(request)

    assert response.status_code == 200 and len(calls) == 1
    upstream = calls[0]
    assert upstream.headers["authorization"] == f"Bearer {UPSTREAM_KEY}"  # never the caller's key
    assert INTERNAL_KEY not in json.dumps(dict(upstream.headers))
    assert upstream.headers["x-openwebui-user-id"] == "employee-a"
    assert "forged" not in upstream.headers.get("x-litellm-call-id", "")
    sent = json.loads(upstream.content)
    assert not (set(sent) & LITELLM_CONTROL_FIELDS)
    assert sent["temperature"] == 0.2 and sent["messages"] == CHAT["messages"]


def test_model_list_with_valid_key():
    app, _ = build_app()
    response = model_list(make_request(app, "/v1/models", {}, authorization=f"Bearer {INTERNAL_KEY}", method="GET"))
    assert response.status_code == 200
    assert json.loads(response.body)["data"][0]["id"] == "ctc-arch-auto"
