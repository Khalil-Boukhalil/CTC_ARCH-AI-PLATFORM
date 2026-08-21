import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

import main
from analytics import build_model_usage
from auth import require_admin_user


USERS = [
    {"id": "user-a", "name": "Employee A", "email": "a@example.com", "role": "user"},
    {"id": "user-b", "name": "Employee B", "email": "b@example.com", "role": "user"},
    {"id": "user-c", "name": "Employee C", "email": "c@example.com", "role": "user"},
]


def usage_row(user_id, model, requests, tokens, status="success"):
    return {
        "user_id": user_id,
        "model": model,
        "model_identifier": f"provider/{model}",
        "provider": "test-provider",
        "status": status,
        "requests": requests,
        "input_tokens": tokens // 2,
        "output_tokens": tokens - tokens // 2,
        "total_tokens": tokens,
        "cost": requests * 0.01,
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

