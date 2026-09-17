"""Budget enforcement at every paid execution path of the AI Router.

Provider calls are mocked with httpx.MockTransport; the budget store is an
in-memory fake. PostgreSQL semantics (concurrency, periods, attribution) are
covered by test_budget_postgres.py.
"""
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from starlette.requests import Request

from router.budget import (
    KIND_ARTIFACT,
    KIND_CHAT,
    KIND_IMAGE_EDIT,
    KIND_IMAGE_GENERATION,
    REASON_GLOBAL_LIMIT,
    REASON_USER_LIMIT,
    Admission,
    BudgetConfig,
    BudgetGuard,
)
from router.config import Settings
from router.executor import LiteLLMExecutor
from router.main import artifact_completions, chat_completions, image_edits, image_generations
from router.service import RoutingService


KEY = "router-test-key"


class FakeStore:
    def __init__(self, *, block_reason=None, error=None):
        self.block_reason = block_reason
        self.error = error
        self.admitted = []
        self.completed = []

    async def admit(self, request):
        if self.error:
            raise self.error
        self.admitted.append(request)
        if self.block_reason:
            return Admission(allowed=False, reason=self.block_reason)
        return Admission(allowed=True, reservation_id=f"00000000-0000-4000-8000-{len(self.admitted):012d}")

    async def complete(self, reservation_id, *, success, cost_usd):
        self.completed.append((reservation_id, success, cost_usd))

    async def close(self):
        pass


class RecordingLiteLLM:
    def __init__(self, handler=None):
        self.calls = []
        self._handler = handler

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self._handler:
            return self._handler(request)
        if request.url.path.endswith("/images/generations") or request.url.path.endswith("/images/edits"):
            return httpx.Response(200, json={"data": [{"b64_json": "cG5n"}]},
                                  headers={"x-litellm-response-cost": "0.04"})
        return httpx.Response(
            200,
            json={"id": "chatcmpl-1", "model": "provider/model", "usage": {"total_tokens": 3},
                  "choices": [{"message": {"role": "assistant", "content": "ok"}}]},
            headers={"x-litellm-response-cost": "0.0012"},
        )


def build_app(store, *, litellm=None, settings=None, config=None):
    settings = settings or Settings(
        router_internal_api_key=KEY, litellm_base_url="http://litellm.test/v1",
        small_model="ctc-openai", strong_model="ctc-openai",
    )
    litellm = litellm or RecordingLiteLLM()
    client = httpx.AsyncClient(transport=httpx.MockTransport(litellm))
    guard = BudgetGuard(config or BudgetConfig(), store)
    state = SimpleNamespace(
        settings=settings,
        routing_service=RoutingService(settings),
        executor=LiteLLMExecutor(settings, client=client),
        budget_guard=guard,
    )
    return SimpleNamespace(state=state), litellm


def make_request(app, path, body, *, user_id="employee-1", content_type=b"application/json", raw=None):
    headers = [(b"content-type", content_type), (b"authorization", f"Bearer {KEY}".encode())]
    if user_id:
        headers.append((b"x-openwebui-user-id", user_id.encode()))
        headers.append((b"x-openwebui-user-email", b"employee@example.com"))
    raw_body = raw if raw is not None else json.dumps(body).encode()
    headers.append((b"content-length", str(len(raw_body)).encode()))
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": raw_body, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": path, "headers": headers, "app": app}, receive)


CHAT_BODY = {"model": "ctc-arch-auto", "messages": [{"role": "user", "content": "Summarise our meeting notes"}]}


def body_of(response):
    return json.loads(response.body)


# --- allowed paths ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_chat_below_limit_executes_router_decision_unchanged_and_links_call_id():
    store = FakeStore()
    app, litellm = build_app(store)
    expected = app.state.routing_service.decide(
        "Summarise our meeting notes", messages=CHAT_BODY["messages"], payload=CHAT_BODY
    )

    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))

    assert response.status_code == 200
    assert len(litellm.calls) == 1
    sent = json.loads(litellm.calls[0].content)
    assert sent["model"] == expected.selected_model  # Router V2 decision is untouched
    admitted = store.admitted[0]
    assert (admitted.user_id, admitted.kind, admitted.model_alias) == ("employee-1", KIND_CHAT, expected.selected_model)
    reservation_id = "00000000-0000-4000-8000-000000000001"
    assert litellm.calls[0].headers["x-litellm-call-id"] == f"{reservation_id}.1"
    assert store.completed == [(reservation_id, True, Decimal("0.0012"))]


@pytest.mark.asyncio
async def test_streaming_chat_completes_hold_without_inventing_a_cost():
    def handler(request):
        return httpx.Response(200, stream=httpx.ByteStream(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'),
                              headers={"content-type": "text/event-stream"})

    store = FakeStore()
    app, litellm = build_app(store, litellm=RecordingLiteLLM(handler))
    response = await chat_completions(make_request(app, "/v1/chat/completions", {**CHAT_BODY, "stream": True}))
    chunks = [chunk async for chunk in response.body_iterator]

    assert chunks and len(litellm.calls) == 1
    assert store.completed == [("00000000-0000-4000-8000-000000000001", True, None)]


@pytest.mark.asyncio
async def test_failed_upstream_releases_the_hold():
    store = FakeStore()
    app, litellm = build_app(store, litellm=RecordingLiteLLM(lambda request: httpx.Response(503, json={})))
    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))

    assert response.status_code == 502
    assert len(litellm.calls) == 2  # selected + fallback, both under one admission
    assert len(store.admitted) == 1
    assert store.completed == [("00000000-0000-4000-8000-000000000001", False, None)]
    assert [call.headers["x-litellm-call-id"] for call in litellm.calls] == [
        "00000000-0000-4000-8000-000000000001.1", "00000000-0000-4000-8000-000000000001.2",
    ]


@pytest.mark.asyncio
async def test_caller_cannot_inject_its_own_litellm_call_id():
    store = FakeStore()
    app, litellm = build_app(store)
    request = make_request(app, "/v1/chat/completions", CHAT_BODY)
    request.scope["headers"].append((b"x-litellm-call-id", b"forged"))
    await chat_completions(request)
    assert litellm.calls[0].headers["x-litellm-call-id"].startswith("00000000-")


# --- blocked paths never reach the provider ----------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("reason, fragment", [
    (REASON_USER_LIMIT, "Your monthly AI budget has been reached"),
    (REASON_GLOBAL_LIMIT, "The company's monthly AI budget has been reached"),
])
async def test_blocked_chat_never_calls_provider_or_fallback(reason, fragment):
    store = FakeStore(block_reason=reason)
    app, litellm = build_app(store)

    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))

    assert response.status_code == 402
    assert litellm.calls == []  # neither the selected model nor the Router V2 fallback ran
    error = body_of(response)["error"]
    assert fragment in error["message"]
    assert error["type"] == "ctc_budget_exceeded"
    for leaked in ("$", "limit_usd", "postgres", "litellm", "openrouter"):
        assert leaked not in error["message"].lower()
    assert store.completed == []


@pytest.mark.asyncio
async def test_blocked_streaming_chat_returns_json_error_before_any_stream():
    store = FakeStore(block_reason=REASON_USER_LIMIT)
    app, litellm = build_app(store)
    response = await chat_completions(make_request(app, "/v1/chat/completions", {**CHAT_BODY, "stream": True}))
    assert response.status_code == 402 and litellm.calls == []


@pytest.mark.asyncio
async def test_image_generation_respects_budget():
    store = FakeStore(block_reason=REASON_USER_LIMIT)
    app, litellm = build_app(store)
    response = await image_generations(make_request(app, "/v1/images/generations", {"prompt": "A facade study"}))
    assert response.status_code == 402 and litellm.calls == []
    assert store.admitted[0].kind == KIND_IMAGE_GENERATION

    allowed = FakeStore()
    app, litellm = build_app(allowed)
    response = await image_generations(make_request(app, "/v1/images/generations", {"prompt": "A facade study"}))
    assert response.status_code == 200 and len(litellm.calls) == 1
    assert litellm.calls[0].headers["x-litellm-call-id"] == "00000000-0000-4000-8000-000000000001"
    assert allowed.completed == [("00000000-0000-4000-8000-000000000001", True, Decimal("0.04"))]


MULTIPART = (
    b"--b\r\nContent-Disposition: form-data; name=\"prompt\"\r\n\r\nmake it blue\r\n"
    b"--b\r\nContent-Disposition: form-data; name=\"image[]\"; filename=\"a.png\"\r\n"
    b"Content-Type: image/png\r\n\r\n\x89PNG\r\n--b--\r\n"
)


@pytest.mark.asyncio
async def test_image_edit_respects_budget():
    store = FakeStore(block_reason=REASON_USER_LIMIT)
    app, litellm = build_app(store)
    request = make_request(app, "/v1/images/edits", None, content_type=b"multipart/form-data; boundary=b", raw=MULTIPART)
    response = await image_edits(request)
    assert response.status_code == 402 and litellm.calls == []
    assert store.admitted[0].kind == KIND_IMAGE_EDIT

    allowed = FakeStore()
    app, litellm = build_app(allowed)
    request = make_request(app, "/v1/images/edits", None, content_type=b"multipart/form-data; boundary=b", raw=MULTIPART)
    response = await image_edits(request)
    assert response.status_code == 200 and len(litellm.calls) == 1
    assert allowed.completed[0][1:] == (True, Decimal("0.04"))


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", ["docx generation plan", "xlsx edit plan"])
async def test_office_artifact_planning_respects_budget(purpose):
    body = {"messages": [{"role": "user", "content": purpose}], "stream": False}
    store = FakeStore(block_reason=REASON_USER_LIMIT)
    app, litellm = build_app(store)
    response = await artifact_completions(make_request(app, "/v1/artifacts/completions", body))
    assert response.status_code == 402 and litellm.calls == []
    assert store.admitted[0].kind == KIND_ARTIFACT
    assert store.admitted[0].model_alias == app.state.settings.artifact_model


@pytest.mark.asyncio
async def test_artifact_and_its_narration_are_separate_holds_each_completed_once():
    store = FakeStore()
    app, litellm = build_app(store)
    body = {"messages": [{"role": "user", "content": "plan"}], "stream": False}
    assert (await artifact_completions(make_request(app, "/v1/artifacts/completions", body))).status_code == 200
    assert (await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))).status_code == 200

    assert [request.kind for request in store.admitted] == [KIND_ARTIFACT, KIND_CHAT]
    assert len(store.completed) == 2
    assert len({reservation for reservation, _, _ in store.completed}) == 2
    call_ids = [call.headers["x-litellm-call-id"] for call in litellm.calls]
    assert call_ids[0] != call_ids[1].split(".")[0]


# --- policy details -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_free_local_models_skip_paid_budget():
    store = FakeStore(block_reason=REASON_USER_LIMIT)
    settings = Settings(router_internal_api_key=KEY, litellm_base_url="http://litellm.test/v1",
                        small_model="ctc-local", strong_model="ctc-local")
    config = BudgetConfig(free_model_aliases=frozenset({"ctc-local"}))
    app, litellm = build_app(store, settings=settings, config=config)
    decision = app.state.routing_service.decide("hello", messages=CHAT_BODY["messages"], payload=CHAT_BODY)
    if {decision.selected_model, decision.fallback_model} != {"ctc-local"}:
        pytest.skip("routing policy selected a non-local model for this prompt")

    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))
    assert response.status_code == 200 and store.admitted == []


def test_request_is_paid_if_any_candidate_is_paid():
    guard = BudgetGuard(BudgetConfig(free_model_aliases=frozenset({"ctc-local"})), FakeStore())
    assert guard.is_paid(("ctc-local", "ctc-openai")) is True
    assert guard.is_paid(("ctc-local", None)) is False
    assert guard.is_paid(("ctc-openai",)) is True


@pytest.mark.asyncio
async def test_database_failure_fails_closed_by_default():
    store = FakeStore(error=OSError("connection refused"))
    app, litellm = build_app(store)
    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))
    assert response.status_code == 503 and litellm.calls == []
    assert "connection" not in body_of(response)["error"]["message"].lower()


@pytest.mark.asyncio
async def test_database_failure_can_be_configured_to_fail_open():
    store = FakeStore(error=OSError("connection refused"))
    app, litellm = build_app(store, config=BudgetConfig(fail_open=True))
    response = await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY))
    assert response.status_code == 200 and len(litellm.calls) == 1


@pytest.mark.asyncio
async def test_unattributed_request_is_checked_against_global_budget_only():
    store = FakeStore()
    app, _ = build_app(store)
    await chat_completions(make_request(app, "/v1/chat/completions", CHAT_BODY, user_id=None))
    assert store.admitted[0].user_id is None


def test_budget_config_reads_environment(monkeypatch):
    monkeypatch.setenv("POSTGRES_HOST", "postgres")
    monkeypatch.setenv("POSTGRES_USER", "u")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    monkeypatch.setenv("POSTGRES_DB", "d")
    monkeypatch.setenv("BUDGET_FREE_MODEL_ALIASES", "ctc-local, ollama-x")
    monkeypatch.setenv("BUDGET_HOLD_CHAT_USD", "0.05")
    config = BudgetConfig.from_environment()
    assert config.enabled is True and config.fail_open is False
    assert config.database_url == "postgresql://u:p@postgres:5432/d"
    assert config.free_model_aliases == {"ctc-local", "ollama-x"}
    assert config.holds_usd[KIND_CHAT] == Decimal("0.05")
    monkeypatch.setenv("BUDGET_ENFORCEMENT_ENABLED", "false")
    assert BudgetGuard.from_environment().store is None
