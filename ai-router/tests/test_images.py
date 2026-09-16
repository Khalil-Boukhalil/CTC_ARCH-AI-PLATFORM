import json
from types import SimpleNamespace

import httpx
import pytest
from starlette.requests import Request

from router.config import Settings
from router.executor import LiteLLMExecutor
from router.main import image_generations, modality


def make_request(*, body: dict, authorization: str | None = "Bearer router-test-key"):
    headers = [(b"content-type", b"application/json")]
    if authorization is not None:
        headers.append((b"authorization", authorization.encode()))
    headers.append((b"x-openwebui-user-id", b"employee-123"))
    raw_body = json.dumps(body).encode()
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": raw_body, "more_body": False}

    app = SimpleNamespace(
        state=SimpleNamespace(
            settings=Settings(router_internal_api_key="router-test-key"),
        )
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/images/generations",
            "headers": headers,
            "app": app,
        },
        receive,
    )
    return request


@pytest.mark.asyncio
async def test_successful_image_generation_uses_configured_alias():
    captured = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        captured["authorization"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"b64_json": "cG5n"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = Settings(
        litellm_base_url="http://litellm.test/v1",
        image_model="ctc-openai-image",
    )
    executor = LiteLLMExecutor(settings, client=client)
    result = await executor.execute_image(
        payload={"model": "untrusted-client-model", "prompt": "Beirut at sunset"},
        incoming_headers={"authorization": "Bearer internal-key"},
    )

    assert result.response.status_code == 200
    assert result.final_model == "ctc-openai-image"
    assert captured["payload"]["model"] == "ctc-openai-image"
    assert captured["authorization"] == "Bearer internal-key"
    await client.aclose()


@pytest.mark.asyncio
async def test_provider_api_error_is_returned_without_secret_leakage(monkeypatch):
    secret = "provider-secret-must-not-leak"
    monkeypatch.setenv("OPENAI_API_KEY", secret)

    async def handler(request: httpx.Request) -> httpx.Response:
        assert secret not in request.headers.values()
        assert secret not in request.content.decode()
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    executor = LiteLLMExecutor(
        Settings(litellm_base_url="http://litellm.test/v1"), client=client
    )
    result = await executor.execute_image(
        payload={"prompt": "Create an image of a villa"},
        incoming_headers={"authorization": "Bearer internal-key"},
    )

    assert result.response.status_code == 429
    assert secret not in result.response.text
    await client.aclose()


@pytest.mark.asyncio
async def test_image_endpoint_requires_internal_authentication():
    request = make_request(
        body={"prompt": "Create an image of a villa"}, authorization=None
    )
    request.app.state.executor = SimpleNamespace()

    response = await image_generations(request)

    assert response.status_code == 401
    assert b"router-test-key" not in response.body


@pytest.mark.asyncio
async def test_modality_endpoint_requires_internal_authentication():
    request = make_request(body={"prompt": "Generate an image"}, authorization=None)

    response = await modality(request)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_authenticated_modality_endpoint_returns_generation():
    request = make_request(body={"prompt": "Generate an image of Beirut"})

    response = await modality(request)

    assert response.status_code == 200
    assert json.loads(response.body)["modality"] == "image_generation"
