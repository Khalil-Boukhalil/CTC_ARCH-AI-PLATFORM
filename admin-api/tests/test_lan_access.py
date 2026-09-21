from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import auth
import lan_access
import lan_cli
import main


SUPER_ID = "22222222-2222-4222-8222-222222222222"
ADMIN_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture(autouse=True)
def identities(monkeypatch):
    users = {
        "super": {"id": SUPER_ID, "email": "owner@example.com", "name": "Owner", "role": "admin"},
        "admin": {"id": ADMIN_ID, "email": "admin@example.com", "name": "Admin", "role": "admin"},
    }
    monkeypatch.setattr(auth, "authenticate_token", lambda token: dict(users[token]) if token in users else (_ for _ in ()).throw(auth._authentication_error()))
    monkeypatch.setattr(auth, "is_superadmin", lambda user_id: user_id == SUPER_ID)
    main.app.dependency_overrides.clear()


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def state(**changes):
    value = {
        "requested_enabled": False,
        "effective_enabled": False,
        "lan_subnet": None,
        "version": 1,
        "requested_at": None,
        "applied_at": None,
        "updated_at": None,
        "last_error": None,
        "apply_status": "idle",
        "applying_version": None,
        "controller_id": None,
        "controller_version": None,
        "controller_last_seen_at": None,
        "controller_subnet": None,
        "controller_host_ip": None,
    }
    value.update(changes)
    return value


def test_superadmin_can_read_and_request_enable_disable(monkeypatch):
    current = state()
    monkeypatch.setattr(lan_access, "get_state", lambda: lan_access._serialize(current))

    def change(enabled, user):
        current["requested_enabled"] = enabled
        return lan_access._serialize(current)

    monkeypatch.setattr(lan_access, "request_state", change)
    with TestClient(main.app) as client:
        assert client.get("/admin/superadmin/lan", headers=headers("super")).status_code == 200
        enabled = client.put("/admin/superadmin/lan", headers=headers("super"), json={"enabled": True})
        disabled = client.put("/admin/superadmin/lan", headers=headers("super"), json={"enabled": False})
    assert enabled.json()["host_action_required"] is True
    assert disabled.json()["requested_enabled"] is False


def test_normal_admin_cannot_manage_lan(monkeypatch):
    monkeypatch.setattr(lan_access, "get_state", lambda: lan_access._serialize(state()))
    with TestClient(main.app) as client:
        assert client.get("/admin/superadmin/lan", headers=headers("admin")).status_code == 403
        assert client.put("/admin/superadmin/lan", headers=headers("admin"), json={"enabled": True}).status_code == 403


def test_invalid_request_is_rejected(monkeypatch):
    monkeypatch.setattr(lan_access, "request_state", lambda *_: pytest.fail("mutation called"))
    with TestClient(main.app) as client:
        assert client.put("/admin/superadmin/lan", headers=headers("super"), json={"enabled": "yes"}).status_code == 422
        assert client.put("/admin/superadmin/lan", headers=headers("super"), json={"enabled": True, "command": "whoami"}).status_code == 422


class AuditCursor:
    def __init__(self):
        self.calls = []
        self.returning = None

    def execute(self, query, params=None):
        self.calls.append((query, params))
        if "SELECT *" in query:
            self.returning = state()
        elif "UPDATE ctc_admin.lan_access" in query:
            self.returning = state(requested_enabled=params[0], version=2)

    def fetchone(self):
        return self.returning


def test_request_is_audited_in_same_transaction(monkeypatch):
    cursor = AuditCursor()

    @contextmanager
    def transaction():
        yield cursor

    monkeypatch.setattr(lan_access, "_transaction", transaction)
    result = lan_access.request_state(True, {"id": SUPER_ID, "email": "owner@example.com"})
    audit = next(params for query, params in cursor.calls if "INSERT INTO ctc_admin.lan_audit_log" in query)
    assert audit[2] == "enable_requested"
    assert result["requested_enabled"] is True


def test_store_failure_is_safe_and_reported(monkeypatch):
    monkeypatch.setattr(lan_access, "get_state", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    with TestClient(main.app) as client:
        response = client.get("/admin/superadmin/lan", headers=headers("super"))
    assert response.status_code == 503
    assert "offline" not in response.text


def test_controller_lifecycle_is_derived_from_verified_state():
    now = datetime.now(timezone.utc)
    unavailable = lan_access._serialize(state())
    enabling = lan_access._serialize(state(requested_enabled=True, controller_last_seen_at=now))
    enabled = lan_access._serialize(state(requested_enabled=True, effective_enabled=True, controller_last_seen_at=now))
    disabling = lan_access._serialize(state(requested_enabled=False, effective_enabled=True, controller_last_seen_at=now))
    stale = lan_access._serialize(state(requested_enabled=True, effective_enabled=True, controller_last_seen_at=now - timedelta(minutes=1)))
    assert unavailable["display_status"] == "error"
    assert enabling["display_status"] == "enabling"
    assert enabled["display_status"] == "enabled"
    assert disabling["display_status"] == "disabling"
    assert stale["display_status"] == "error"


def test_host_result_validation_rejects_unsafe_values_before_database():
    with pytest.raises(ValueError, match="subnet is required"):
        lan_cli.record_result(True, "host:test")
    with pytest.raises(ValueError):
        lan_cli.record_result(True, "host:test", "192.168.1.7/24")
    with pytest.raises(ValueError, match="outside"):
        lan_cli.heartbeat("host:test", "1.0.0", "192.168.1.0/24", "10.0.0.4")
    with pytest.raises(ValueError, match="identity"):
        lan_cli.record_result(False, "browser:attacker")


class ResultCursor:
    def __init__(self):
        self.row = state(effective_enabled=True, lan_subnet="192.168.1.0/24")
        self.audit_action = None
        self.failure_params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=None):
        if "SET effective_enabled = false" in query:
            self.failure_params = params
            self.row = state(effective_enabled=False, lan_subnet=None, last_error=params[1])
        if "INSERT INTO ctc_admin.lan_audit_log" in query:
            self.audit_action = params[1]

    def fetchone(self):
        return self.row


class ResultConnection:
    def __init__(self):
        self.cursor_value = ResultCursor()
        self.committed = False

    def cursor(self, **_kwargs):
        return self.cursor_value

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


def test_host_failure_is_recorded_fail_closed(monkeypatch):
    connection = ResultConnection()
    monkeypatch.setattr(lan_cli, "_connection", lambda: connection)
    lan_cli.record_result(True, "host:test", error="proxy verification failed")
    assert connection.cursor_value.row["effective_enabled"] is False
    assert connection.cursor_value.audit_action == "apply_failed"
    assert connection.cursor_value.failure_params[3:] == (None, None)
    assert connection.committed is True
