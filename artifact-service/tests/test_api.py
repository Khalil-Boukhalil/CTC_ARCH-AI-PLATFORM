"""Endpoint tests with the AI Router mocked (no provider or paid call)."""
import base64
import io
import json

import httpx
import pytest
import pytest_asyncio
from openpyxl import load_workbook

from app.config import Settings
from app.main import app
from app.router_client import RouterSpecClient, extract_json_object

KEY = "artifact-internal-test-key"
SPEC = {"spec": {"artifact_type": "xlsx", "title": "Estimate Project", "sheets": [{
    "name": "Estimate", "columns": [{"header": "Item", "format": "text"}, {"header": "Amount", "format": "currency"}],
    "rows": [["Concrete", 42500], ["Masonry", 18750]], "totals": {"Amount": "sum"}}]}}
EDIT_PLAN = {"artifact_type": "xlsx", "operations": [
    {"op": "multiply_range", "sheet": "Estimate", "range": "B2:B3", "factor": 1.05}
]}


def router_stub(replies):
    """A fake AI Router that returns canned chat completions in order."""
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append({"payload": payload, "headers": dict(request.headers), "path": request.url.path})
        content = replies[min(len(calls) - 1, len(replies) - 1)]
        return httpx.Response(200, json={"model": "GPT-5.6 Luna", "choices": [{"message": {"role": "assistant", "content": content}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}},
                              headers={"x-litellm-provider": "openai"})

    return calls, httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest_asyncio.fixture
async def client(monkeypatch):
    settings = Settings(router_base_url="http://router.test/v1", router_api_key="router-key", internal_api_key=KEY)
    app.state.settings = settings
    app.state.spec_client = None
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://artifacts.test") as http:
        yield http, settings


def install_router(settings, replies):
    calls, mock = router_stub(replies)
    app.state.spec_client = RouterSpecClient(settings, client=mock)
    return calls


@pytest.mark.asyncio
async def test_endpoints_require_internal_key(client):
    http, _ = client
    assert (await http.post("/v1/artifacts/intent", json={"prompt": "Create an Excel file"})).status_code == 401
    assert (await http.post("/v1/artifacts/generate", json={"messages": []}, headers={"Authorization": "Bearer wrong"})).status_code == 401
    assert (await http.get("/health")).status_code == 200


@pytest.mark.asyncio
async def test_intent_endpoint(client):
    http, _ = client
    response = await http.post("/v1/artifacts/intent", json={"prompt": "Create an Excel BOQ from this information"}, headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 200 and response.json()["artifact_type"] == "xlsx"
    response = await http.post("/v1/artifacts/intent", json={"prompt": "What is concrete?"}, headers={"Authorization": f"Bearer {KEY}"})
    assert response.json()["artifact"] is False


@pytest.mark.asyncio
async def test_generate_returns_real_xlsx_and_forwards_user_headers(client):
    http, settings = client
    calls = install_router(settings, [json.dumps(SPEC)])
    response = await http.post(
        "/v1/artifacts/generate",
        json={"messages": [{"role": "user", "content": "Create an Excel estimate: concrete 42,500 and masonry 18,750"}]},
        headers={"Authorization": f"Bearer {KEY}", "X-OpenWebUI-User-Id": "emp-1", "X-OpenWebUI-User-Role": "user", "X-Request-Id": "req-9"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["artifact_type"] == "xlsx" and body["filename"] == "Estimate_Project.xlsx"
    assert body["content_type"].endswith("spreadsheetml.sheet")
    assert body["model_display_name"] == "GPT-5.6 Luna" and body["attempts"] == 1
    assert body["usage"]["total_tokens"] == 150
    workbook = load_workbook(io.BytesIO(base64.b64decode(body["content_base64"])))
    assert workbook["Estimate"]["B4"].value == "=SUM(B2:B3)"
    assert body["size"] == len(base64.b64decode(body["content_base64"]))
    # routed through the AI Router's configured artifact specialist with employee identity forwarded
    call = calls[0]
    assert call["payload"]["model"] == "ctc-claude-opus" and call["payload"]["stream"] is False
    assert call["path"] == "/v1/artifacts/completions"
    assert call["headers"]["authorization"] == "Bearer router-key"
    assert call["headers"]["x-openwebui-user-id"] == "emp-1" and call["headers"]["x-request-id"] == "req-9"
    assert call["payload"]["messages"][0]["role"] == "system"
    assert "Create an Excel estimate" in call["payload"]["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_edit_returns_new_version_without_mutating_source(client):
    http, settings = client
    from openpyxl import Workbook
    workbook = Workbook(); sheet = workbook.active; sheet.title = "Estimate"
    sheet.append(["Item", "Rate"]); sheet.append(["Labour", 100]); sheet.append(["Plant", 200])
    buffer = io.BytesIO(); workbook.save(buffer); source = buffer.getvalue()
    calls = install_router(settings, [json.dumps(EDIT_PLAN)])
    response = await http.post(
        "/v1/artifacts/edit",
        json={"artifact_type": "xlsx", "messages": [{"role": "user", "content": "Increase the rates by 5%"}],
              "source_base64": base64.b64encode(source).decode(), "source_filename": "BOQ_v1.xlsx", "version": 2},
        headers={"Authorization": f"Bearer {KEY}", "X-OpenWebUI-User-Id": "emp-1"},
    )
    assert response.status_code == 200, response.text
    body = response.json(); edited = load_workbook(io.BytesIO(base64.b64decode(body["content_base64"])))
    original = load_workbook(io.BytesIO(source))
    assert body["filename"] == "BOQ_v2.xlsx" and body["version"] == 2
    assert edited["Estimate"]["B2"].value == 105 and edited["Estimate"]["B3"].value == 210
    assert original["Estimate"]["B2"].value == 100
    assert calls[0]["payload"]["model"] == "ctc-claude-opus"
    assert calls[0]["path"] == "/v1/artifacts/completions"
    assert "edit planner" in calls[0]["payload"]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_invalid_spec_is_repaired_once_then_rejected(client):
    http, settings = client
    broken = json.dumps({"spec": {"artifact_type": "xlsx", "title": "x", "sheets": [{"name": "S", "columns": [{"header": "A"}], "rows": [["a", "b"]]}]}})
    calls = install_router(settings, [broken, json.dumps(SPEC)])
    response = await http.post("/v1/artifacts/generate", json={"messages": [{"role": "user", "content": "Create an Excel file of this"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 200 and response.json()["attempts"] == 2
    assert "did not validate" in calls[1]["payload"]["messages"][-1]["content"]

    install_router(settings, [broken, broken, broken])
    response = await http.post("/v1/artifacts/generate", json={"messages": [{"role": "user", "content": "Create an Excel file of this"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 422 and response.json()["error"]["type"] == "invalid_specification"


@pytest.mark.asyncio
async def test_model_code_or_prose_is_never_executed(client):
    http, settings = client
    hostile = "Sure! ```python\nimport os; os.system('rm -rf /')\n``` " + json.dumps(
        {"spec": {"artifact_type": "docx", "title": "../../etc/passwd", "blocks": [{"type": "paragraph", "text": "hello"}],
                  "filename": "../../escape.docx"}})
    install_router(settings, [hostile, json.dumps({"spec": {"artifact_type": "docx", "title": "../../etc/passwd",
                                                             "blocks": [{"type": "paragraph", "text": "hello"}]}})])
    response = await http.post("/v1/artifacts/generate", json={"messages": [{"role": "user", "content": "Create a Word document"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 200
    # unknown 'filename' field forced a repair; the server chose the name from the title slug
    assert response.json()["attempts"] == 2
    assert response.json()["filename"] == "etc_passwd.docx"


@pytest.mark.asyncio
async def test_generate_without_explicit_intent_or_with_bad_type(client):
    http, settings = client
    install_router(settings, [json.dumps(SPEC)])
    response = await http.post("/v1/artifacts/generate", json={"messages": [{"role": "user", "content": "What is concrete?"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 400 and response.json()["error"]["type"] == "no_artifact_intent"
    response = await http.post("/v1/artifacts/generate", json={"artifact_type": "exe", "messages": [{"role": "user", "content": "x"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_oversized_artifact_is_refused(client):
    http, settings = client
    app.state.settings = Settings(router_base_url=settings.router_base_url, router_api_key=settings.router_api_key,
                                  internal_api_key=KEY, max_artifact_bytes=1000)
    install_router(app.state.settings, [json.dumps(SPEC)])
    response = await http.post("/v1/artifacts/generate", json={"artifact_type": "xlsx", "messages": [{"role": "user", "content": "Create an Excel file"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_router_failure_is_reported_as_upstream_error(client):
    http, settings = client

    async def failing(request):
        return httpx.Response(502, json={"error": "down"})

    app.state.spec_client = RouterSpecClient(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(failing)))
    response = await http.post("/v1/artifacts/generate", json={"artifact_type": "docx", "messages": [{"role": "user", "content": "Create a Word report"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 502


def test_extract_json_object_tolerates_fences_and_prose():
    assert extract_json_object("Here you go:\n```json\n{\"spec\": {\"a\": 1}}\n```\nDone.") == {"spec": {"a": 1}}
    with pytest.raises(ValueError):
        extract_json_object("no json here")
    with pytest.raises(ValueError):
        extract_json_object("[1,2]")


BUDGET_BLOCK = {"error": {"message": "Your monthly AI budget has been reached. Contact an administrator if additional usage is required.",
                          "type": "ctc_budget_exceeded", "code": "user_limit"}}


def budget_blocking_router():
    calls = []

    async def blocked(request):
        calls.append(request)
        return httpx.Response(402, json=BUDGET_BLOCK)

    return calls, httpx.AsyncClient(transport=httpx.MockTransport(blocked))


@pytest.mark.asyncio
async def test_docx_generation_budget_block_is_passed_through_without_repair_retries(client):
    http, settings = client
    calls, mock = budget_blocking_router()
    app.state.spec_client = RouterSpecClient(settings, client=mock)
    response = await http.post("/v1/artifacts/generate", json={"artifact_type": "docx", "messages": [{"role": "user", "content": "Create a Word report"}]},
                               headers={"Authorization": f"Bearer {KEY}", "X-OpenWebUI-User-Id": "emp-1"})
    assert response.status_code == 402
    assert response.json() == BUDGET_BLOCK
    assert len(calls) == 1  # no repair attempt after a budget block


@pytest.mark.asyncio
async def test_office_edit_budget_block_is_passed_through(client):
    http, settings = client
    from openpyxl import Workbook
    workbook = Workbook(); workbook.active.append(["Item", "Rate"])
    buffer = io.BytesIO(); workbook.save(buffer)
    calls, mock = budget_blocking_router()
    app.state.spec_client = RouterSpecClient(settings, client=mock)
    response = await http.post(
        "/v1/artifacts/edit",
        json={"artifact_type": "xlsx", "messages": [{"role": "user", "content": "Increase the rates by 5%"}],
              "source_base64": base64.b64encode(buffer.getvalue()).decode(), "source_filename": "BOQ_v1.xlsx", "version": 2},
        headers={"Authorization": f"Bearer {KEY}", "X-OpenWebUI-User-Id": "emp-1"},
    )
    assert response.status_code == 402 and response.json()["error"]["type"] == "ctc_budget_exceeded"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_non_budget_402_is_still_a_generic_upstream_error(client):
    http, settings = client

    async def other(request):
        return httpx.Response(402, json={"error": {"message": "provider billing detail", "type": "insufficient_quota"}})

    app.state.spec_client = RouterSpecClient(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(other)))
    response = await http.post("/v1/artifacts/generate", json={"artifact_type": "docx", "messages": [{"role": "user", "content": "Create a Word report"}]},
                               headers={"Authorization": f"Bearer {KEY}"})
    assert response.status_code == 502 and "billing" not in response.text
