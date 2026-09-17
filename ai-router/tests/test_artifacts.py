import json
from types import SimpleNamespace

import httpx
import pytest
from starlette.requests import Request

from router.config import Settings
from router.executor import LiteLLMExecutor
from router.main import artifact_completions


def make_request(body: dict, *, authorization: str | None = "Bearer router-test-key", executor=None):
    headers = [(b"content-type", b"application/json")]
    if authorization:
        headers.append((b"authorization", authorization.encode()))
    raw_body = json.dumps(body).encode()
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": raw_body, "more_body": False}

    settings = Settings(router_internal_api_key="router-test-key", artifact_model="ctc-claude-opus")
    app = SimpleNamespace(state=SimpleNamespace(settings=settings, executor=executor))
    return Request({"type": "http", "method": "POST", "path": "/v1/artifacts/completions", "headers": headers, "app": app}, receive)


@pytest.mark.asyncio
async def test_artifact_executor_forces_configured_specialist_alias():
    captured = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "anthropic/claude-opus-5", "choices": [{"message": {"content": "{}"}}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    executor = LiteLLMExecutor(Settings(litellm_base_url="http://litellm.test/v1", artifact_model="ctc-claude-opus"), client=client)
    result = await executor.execute_artifact(
        payload={"model": "untrusted-client-model", "messages": [{"role": "user", "content": "plan"}], "stream": True},
        incoming_headers={"authorization": "Bearer internal-key"},
    )
    assert result.final_model == "ctc-claude-opus" and result.fallback_used is False
    assert captured["payload"]["model"] == "ctc-claude-opus"
    assert captured["payload"]["stream"] is False
    await client.aclose()


@pytest.mark.asyncio
async def test_artifact_endpoint_requires_auth_and_rejects_streaming():
    response = await artifact_completions(make_request({"messages": []}, authorization=None, executor=SimpleNamespace()))
    assert response.status_code == 401
    response = await artifact_completions(make_request({"messages": [], "stream": True}, executor=SimpleNamespace()))
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_artifact_endpoint_attributes_final_specialist_model():
    upstream = httpx.Response(
        200,
        json={"model": "openrouter/anthropic/claude-opus-5", "choices": [{"message": {"content": "{}"}}],
              "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
        headers={"x-litellm-provider": "openrouter", "x-litellm-response-cost": "0.01"},
    )

    class Executor:
        async def execute_artifact(self, **kwargs):
            return SimpleNamespace(response=upstream, final_model="ctc-claude-opus", fallback_used=False)

    response = await artifact_completions(make_request(
        {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "plan"}], "stream": False},
        executor=Executor(),
    ))
    body = json.loads(response.body)
    assert response.status_code == 200
    assert body["model"] == "Claude Opus 5"
