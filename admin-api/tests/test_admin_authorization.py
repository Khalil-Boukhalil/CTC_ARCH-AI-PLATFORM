"""Every administrator route rejects employees and anonymous callers server-side.

Routes are discovered from the application, so a new /admin endpoint that
forgets the administrator dependency fails this test.
"""
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import auth
import main


TOKENS = {
    "employee-token": {"id": "user-a", "name": "Employee", "email": "a@example.com", "role": "user"},
    "pending-token": {"id": "user-p", "name": "Pending", "email": "p@example.com", "role": "pending"},
}


@pytest.fixture(autouse=True)
def fake_openwebui(monkeypatch):
    def authenticate(token):
        if token not in TOKENS:
            raise auth._authentication_error()
        return dict(TOKENS[token])

    main.app.dependency_overrides.clear()
    monkeypatch.setattr(auth, "authenticate_token", authenticate)


def admin_routes():
    for route in main.app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/admin"):
            for method in sorted(route.methods - {"HEAD"}):
                yield method, re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", route.path)


ROUTES = list(admin_routes())


def test_admin_surface_is_discovered():
    paths = {path for _, path in ROUTES}
    assert "/admin/usage" in paths and "/admin/costs/overview" in paths and "/admin/collaboration/analytics" in paths
    assert len(ROUTES) >= 11


@pytest.mark.parametrize("method, path", ROUTES)
@pytest.mark.parametrize("token, expected", [("employee-token", 403), ("pending-token", 403), (None, 401), ("forged", 401)])
def test_non_admin_callers_are_rejected(method, path, token, expected):
    client = TestClient(main.app)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = client.request(method, path, headers=headers, json={})
    assert response.status_code == expected, (method, path, response.text)


def test_role_cookie_or_header_claims_do_not_grant_admin():
    client = TestClient(main.app)
    response = client.get("/admin/costs/overview", headers={
        "Authorization": "Bearer employee-token", "X-OpenWebUI-User-Role": "admin", "X-Role": "admin",
    }, cookies={"role": "admin"})
    assert response.status_code == 403


def test_api_schema_and_docs_are_not_published_by_default():
    client = TestClient(main.app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
