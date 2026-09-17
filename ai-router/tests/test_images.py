import json
from types import SimpleNamespace

import httpx
import pytest
from starlette.requests import Request

from router.config import Settings
from router.executor import LiteLLMExecutor
from router.main import image_edits, image_generations, modality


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
        litellm_api_key="router-upstream-key",
    )
    executor = LiteLLMExecutor(settings, client=client)
    result = await executor.execute_image(
        payload={"model": "untrusted-client-model", "prompt": "Beirut at sunset"},
        incoming_headers={"authorization": "Bearer internal-key"},
    )

    assert result.response.status_code == 200
    assert result.final_model == "ctc-openai-image"
    assert captured["payload"]["model"] == "ctc-openai-image"
    # The caller's internal key is never relayed; the router uses its own credential.
    assert captured["authorization"] == "Bearer router-upstream-key"
    await client.aclose()


@pytest.mark.asyncio
async def test_successful_image_edit_forces_alias_in_query_and_preserves_multipart():
    captured = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["content"] = request.content
        captured["content_type"] = request.headers.get("content-type")
        return httpx.Response(
            200,
            json={"data": [{"b64_json": "cG5n"}]},
            headers={"x-litellm-model-name": "openai/gpt-image-test"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    executor = LiteLLMExecutor(
        Settings(litellm_base_url="http://litellm.test/v1", image_model="ctc-openai-image"),
        client=client,
    )
    body = b"--boundary\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nuntrusted\r\n--boundary--\r\n"
    result = await executor.execute_image_edit(
        multipart_body=body,
        content_type="multipart/form-data; boundary=boundary",
        incoming_headers={"authorization": "Bearer internal-key"},
    )

    assert result.final_model == "ctc-openai-image"
    assert "model=ctc-openai-image" in captured["url"]
    assert captured["content"] == body
    assert captured["content_type"] == "multipart/form-data; boundary=boundary"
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


@pytest.mark.asyncio
async def test_authenticated_modality_distinguishes_edit_from_analysis():
    request = make_request(body={"prompt": "Change the facade to stone", "has_image": True})
    response = await modality(request)
    assert json.loads(response.body)["modality"] == "image_editing"

    request = make_request(body={"prompt": "Describe this image", "has_image": True})
    response = await modality(request)
    assert json.loads(response.body)["modality"] == "image_analysis"


def make_multipart_request(body: bytes, *, authorization="Bearer router-test-key", executor=None, max_bytes=1024):
    headers = [
        (b"content-type", b"multipart/form-data; boundary=test-boundary"),
        (b"content-length", str(len(body)).encode()),
    ]
    if authorization:
        headers.append((b"authorization", authorization.encode()))
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    app = SimpleNamespace(state=SimpleNamespace(
        settings=Settings(router_internal_api_key="router-test-key", image_edit_max_bytes=max_bytes),
        executor=executor,
    ))
    return Request({"type": "http", "method": "POST", "path": "/v1/images/edits", "headers": headers, "app": app}, receive)


@pytest.mark.asyncio
async def test_image_edit_endpoint_requires_auth_and_enforces_size_limit():
    assert (await image_edits(make_multipart_request(b"payload", authorization=None))).status_code == 401
    assert (await image_edits(make_multipart_request(b"too-large", max_bytes=3))).status_code == 413


@pytest.mark.asyncio
async def test_image_edit_endpoint_returns_trusted_execution_metadata():
    upstream = httpx.Response(
        200,
        json={"data": [{"b64_json": "cG5n"}]},
        headers={"x-litellm-model-name": "openai/gpt-image-test", "x-litellm-response-cost": "0.02"},
    )

    class Executor:
        async def execute_image_edit(self, **kwargs):
            assert kwargs["multipart_body"] == b"payload"
            return SimpleNamespace(response=upstream, final_model="ctc-openai-image")

    response = await image_edits(make_multipart_request(b"payload", executor=Executor()))
    assert response.status_code == 200
    assert response.headers["x-ctc-model-alias"] == "ctc-openai-image"
    assert response.headers["x-ctc-model-used"] == "openai/gpt-image-test"
