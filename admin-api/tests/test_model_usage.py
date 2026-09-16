import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

import main
import database
from analytics import build_model_usage
from auth import require_admin_user


USERS = [
    {"id": "user-a", "name": "Employee A", "email": "a@example.com", "role": "user"},
    {"id": "user-b", "name": "Employee B", "email": "b@example.com", "role": "user"},
    {"id": "user-c", "name": "Employee C", "email": "c@example.com", "role": "user"},
]


def usage_row(
    user_id,
    model,
    requests,
    tokens,
    status="success",
    provider="test-provider",
    cost=None,
    model_identifier=None,
):
    return {
        "user_id": user_id,
        "model": model,
        "model_identifier": model_identifier or f"provider/{model}",
        "provider": provider,
        "status": status,
        "requests": requests,
        "input_tokens": tokens // 2,
        "output_tokens": tokens - tokens // 2,
        "total_tokens": tokens,
        "cost": requests * 0.01 if cost is None else cost,
    }


def test_small_is_most_used_for_two_small_and_one_strong():
    result = build_model_usage(
        USERS,
        [
            usage_row("user-a", "small", 2, 20),
            usage_row("user-a", "strong", 1, 30),
        ],
    )

    assert result["users"][0]["most_used_model"] == "small"


def test_strong_is_most_used_for_second_user():
    result = build_model_usage(
        USERS,
        [
            usage_row("user-b", "small", 1, 20),
            usage_row("user-b", "strong", 3, 60),
        ],
    )

    user = next(item for item in result["users"] if item["user_id"] == "user-b")
    assert user["most_used_model"] == "strong"


def test_user_without_usage_is_included_with_zeroes():
    result = build_model_usage(USERS, [usage_row("user-a", "small", 1, 10)])
    user = next(item for item in result["users"] if item["user_id"] == "user-c")

    assert user["requests"] == 0
    assert user["total_tokens"] == 0
    assert user["cost"] == 0.0
    assert user["models"] == []
    assert user["most_used_model"] is None


def test_failed_selected_model_is_not_counted_but_successful_fallback_is():
    result = build_model_usage(
        USERS,
        [
            usage_row("user-a", "small", 1, 0, status="failure"),
            usage_row("user-a", "strong", 1, 50, status="success"),
        ],
    )
    user = result["users"][0]

    assert user["requests"] == 1
    assert user["most_used_model"] == "strong"
    assert [model["model"] for model in result["models"]] == ["strong"]


def test_gateway_spend_is_provider_independent_and_reconciles():
    result = build_model_usage(
        USERS,
        [
            usage_row("user-a", "ctc-openai", 1, 100, provider="openai", cost=0.01),
            usage_row(
                "default_user_id", "ctc-qwen-flash", 1, 200,
                provider="openrouter", cost=0.02,
                model_identifier="openrouter/qwen/qwen3.7-flash",
            ),
            usage_row(
                "default_user_id", "ctc-gemini", 1, 300,
                provider="openrouter", cost=0.03,
                model_identifier="openrouter/google/gemini-3.8-flash",
            ),
            usage_row(
                None, "ctc-claude-sonnet", 1, 400,
                provider="openrouter", cost=0.04,
                model_identifier="openrouter/anthropic/claude-sonnet-5",
            ),
            usage_row("user-a", "ctc-local", 1, 50, provider="ollama", cost=0.0),
        ],
    )

    model_costs = {model["model"]: model["cost"] for model in result["models"]}
    assert model_costs["ctc-openai"] > 0
    assert model_costs["ctc-qwen-flash"] > 0
    assert model_costs["ctc-gemini"] > 0
    assert model_costs["ctc-claude-sonnet"] > 0
    assert model_costs["ctc-local"] == 0

    provider_costs = {
        provider["provider"]: provider["cost"] for provider in result["providers"]
    }
    assert provider_costs == pytest.approx(
        {"openai": 0.01, "openrouter": 0.09, "ollama": 0.0}
    )
    assert result["totals"]["cost"] == pytest.approx(0.10)
    assert result["totals"]["cost"] == pytest.approx(sum(model_costs.values()))
    assert result["totals"]["cost"] == pytest.approx(sum(provider_costs.values()))

    employee = next(user for user in result["users"] if user["user_id"] == "user-a")
    assert employee["cost"] == pytest.approx(0.01)
    assert {model["model"] for model in employee["models"]} == {
        "ctc-openai", "ctc-local"
    }


def test_model_usage_query_keeps_default_and_unattributed_gateway_rows(monkeypatch):
    executed = {}

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, query):
            executed["query"] = query

        def fetchall(self):
            return [(
                "default_user_id", "ctc-qwen-flash",
                "openrouter/qwen/qwen3.7-flash", "openrouter", "success",
                1, 10, 20, 30, 0.0001,
            )]

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def close(self):
            pass

    for name in (
        "POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB",
        "POSTGRES_USER", "POSTGRES_PASSWORD",
    ):
        monkeypatch.setenv(name, "test")
    monkeypatch.setattr(database.psycopg2, "connect", lambda **kwargs: FakeConnection())

    rows = database.get_model_usage_rows()

    assert "default_user_id" not in executed["query"]
    assert "WHERE status = 'success'" in executed["query"]
    assert rows[0]["user_id"] == "default_user_id"
    assert rows[0]["provider"] == "openrouter"
    assert rows[0]["cost"] == pytest.approx(0.0001)


@pytest.fixture(autouse=True)
def clear_dependency_overrides():
    main.app.dependency_overrides.clear()
    yield
    main.app.dependency_overrides.clear()


def test_normal_employee_cannot_access_model_analytics():
    def employee_override():
        raise HTTPException(status_code=403, detail="admin required")

    main.app.dependency_overrides[require_admin_user] = employee_override
    response = TestClient(main.app).get("/admin/model-usage")

    assert response.status_code == 403


def test_administrator_can_access_model_analytics(monkeypatch):
    def admin_override(request: Request):
        request.state.openwebui_token = "test-admin-token"
        request.state.openwebui_user = {"id": "admin", "role": "admin"}
        return request.state.openwebui_user

    main.app.dependency_overrides[require_admin_user] = admin_override
    monkeypatch.setattr(main, "get_openwebui_users", lambda token: USERS)
    monkeypatch.setattr(
        main,
        "get_model_usage_rows",
        lambda: [usage_row("user-a", "small", 2, 20)],
    )

    response = TestClient(main.app).get("/admin/model-usage")

    assert response.status_code == 200
    assert response.json()["models"][0]["model"] == "small"
