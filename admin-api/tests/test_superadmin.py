import pytest
from fastapi.testclient import TestClient

import auth
import main
import platform_roles


ADMIN_ID = "11111111-1111-4111-8111-111111111111"
SUPER_ID = "22222222-2222-4222-8222-222222222222"


@pytest.fixture(autouse=True)
def identities(monkeypatch):
    users = {
        "admin-token": {"id": ADMIN_ID, "email": "admin@example.com", "name": "Admin", "role": "admin"},
        "super-token": {"id": SUPER_ID, "email": "owner@example.com", "name": "Owner", "role": "admin"},
        "user-token": {"id": "33333333-3333-4333-8333-333333333333", "email": "user@example.com", "name": "User", "role": "user"},
    }

    def authenticate(token):
        if token not in users:
            raise auth._authentication_error()
        return dict(users[token])

    monkeypatch.setattr(auth, "authenticate_token", authenticate)
    monkeypatch.setattr(auth, "is_superadmin", lambda user_id: user_id == SUPER_ID)
    monkeypatch.setattr(main, "is_superadmin", lambda user_id: user_id == SUPER_ID)
    main.app.dependency_overrides.clear()


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_superadmin_endpoint_requires_platform_entitlement():
    with TestClient(main.app) as client:
        assert client.get("/admin/superadmin/status", headers=headers("super-token")).status_code == 200
        assert client.get("/admin/superadmin/status", headers=headers("admin-token")).status_code == 403
        assert client.get("/admin/superadmin/status", headers=headers("user-token")).status_code == 403
        assert client.get("/admin/superadmin/status").status_code == 401


def test_existing_admin_permissions_are_unchanged(monkeypatch):
    monkeypatch.setattr(main, "get_openwebui_users", lambda token: [])
    monkeypatch.setattr(main, "get_usage_by_user", lambda: {})
    with TestClient(main.app) as client:
        response = client.get("/admin/usage", headers=headers("admin-token"))
    assert response.status_code == 200 and response.json() == []


def test_access_endpoint_reports_admin_and_superadmin():
    with TestClient(main.app) as client:
        regular = client.get("/admin/platform/access", headers=headers("admin-token")).json()
        elevated = client.get("/admin/platform/access", headers=headers("super-token")).json()
    assert regular["platform_role"] == "ADMIN" and regular["is_superadmin"] is False
    assert elevated["platform_role"] == "SUPERADMIN" and elevated["is_superadmin"] is True


def test_missing_bootstrap_configuration_is_safe(monkeypatch):
    monkeypatch.delenv(platform_roles.SUPERADMIN_ENV, raising=False)
    assert platform_roles.bootstrap_superadmins(connection_factory=lambda: pytest.fail("database opened")) == {
        "configured": 0,
        "inserted": 0,
    }


def test_invalid_bootstrap_configuration_is_rejected():
    with pytest.raises(ValueError, match="invalid Open WebUI user UUID"):
        platform_roles.configured_superadmin_ids("owner@example.com")


class FakeCursor:
    def __init__(self, existing):
        self.existing = existing
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params):
        user_id = params[0]
        self.rowcount = int(user_id not in self.existing)
        self.existing.add(user_id)


class FakeConnection:
    def __init__(self):
        self.existing = set()
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self.existing)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


def test_bootstrap_is_idempotent_and_prevents_duplicates():
    connection = FakeConnection()
    factory = lambda: connection
    configured = f"{SUPER_ID}, {SUPER_ID}"
    first = platform_roles.bootstrap_superadmins(configured, factory)
    second = platform_roles.bootstrap_superadmins(configured, factory)
    assert first == {"configured": 1, "inserted": 1}
    assert second == {"configured": 1, "inserted": 0}
    assert connection.existing == {SUPER_ID}
    assert connection.commits == 2
