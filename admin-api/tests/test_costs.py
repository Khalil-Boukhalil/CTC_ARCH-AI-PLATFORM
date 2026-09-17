"""AI Costs & Limits Admin API.

Authorization tests run everywhere. Reporting/audit tests need a disposable
PostgreSQL instance in BUDGET_TEST_DATABASE_URL (see ai-router/tests/test_budget_postgres.py).
"""
import ast
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import pytest
from fastapi.testclient import TestClient

import auth
import costs
import main


ADMIN = {"id": "admin-1", "name": "Admin", "email": "admin@example.com", "role": "admin"}
EMPLOYEE = {"id": "user-a", "name": "Employee A", "email": "a@example.com", "role": "user"}
USERS = [ADMIN, EMPLOYEE, {"id": "user-b", "name": "Employee B", "email": "b@example.com", "role": "user"}]
TOKENS = {"admin-token": ADMIN, "employee-token": EMPLOYEE}


@pytest.fixture(autouse=True)
def fake_openwebui(monkeypatch):
    def authenticate(token):
        if token not in TOKENS:
            raise auth._authentication_error()
        return dict(TOKENS[token])

    main.app.dependency_overrides.clear()
    monkeypatch.setattr(auth, "authenticate_token", authenticate)
    monkeypatch.setattr(costs, "get_openwebui_users", lambda token: [dict(user) for user in USERS])


def client(token):
    return TestClient(main.app, headers={"Authorization": f"Bearer {token}"} if token else {})


# --- authorization (server-side, no database needed) --------------------------------

MUTATIONS = [
    ("put", "/admin/costs/settings", {"warning_threshold_percent": 50}),
    ("put", "/admin/costs/global", {"monthly_limit_usd": 1000}),
    ("put", "/admin/costs/users/user-a", {"monthly_limit_usd": 1000}),
    ("put", "/admin/costs/users/user-a", {"paid_access_enabled": True}),
    ("delete", "/admin/costs/users/user-a", None),
]
READS = ["/admin/costs/overview", "/admin/costs/users/user-a", "/admin/costs/blocked", "/admin/costs/audit"]


@pytest.fixture
def no_database(monkeypatch):
    def refuse():
        raise AssertionError("authorization must be rejected before any database access")

    monkeypatch.setattr(costs, "_connection", refuse)


@pytest.mark.parametrize("method, path, body", MUTATIONS)
def test_employee_cannot_change_budgets_via_direct_api_calls(no_database, method, path, body):
    response = getattr(client("employee-token"), method)(path, **({"json": body} if body else {}))
    assert response.status_code == 403


@pytest.mark.parametrize("path", READS)
def test_employee_cannot_view_company_or_employee_spending(no_database, path):
    assert client("employee-token").get(path).status_code == 403


@pytest.mark.parametrize("method, path, body", MUTATIONS)
def test_unauthenticated_budget_calls_are_rejected(no_database, method, path, body):
    response = getattr(client(None), method)(path, **({"json": body} if body else {}))
    assert response.status_code == 401


def test_employee_role_claim_in_body_is_ignored(no_database):
    response = client("employee-token").put(
        "/admin/costs/users/user-a", json={"monthly_limit_usd": 5, "role": "admin"}
    )
    assert response.status_code == 403


# --- status policy -----------------------------------------------------------------------

@pytest.mark.parametrize("used, limit, expected", [
    ("0", "100", "normal"),
    ("79.99", "100", "normal"),
    ("80", "100", "warning"),
    ("99.99", "100", "warning"),
    ("100", "100", "blocked"),
    ("140", "100", "blocked"),
    ("0", "0", "blocked"),
    ("5", None, "unlimited"),
])
def test_warning_threshold_status(used, limit, expected):
    assert costs.budget_status(Decimal(used), None if limit is None else Decimal(limit), Decimal("80")) == expected


def test_disabled_status_and_percentages():
    assert costs.budget_status(Decimal("0"), Decimal("10"), 80, enabled=False) == "disabled"
    assert costs.budget_status(Decimal("6"), Decimal("10"), 60) == "warning"
    assert costs.usage_percent(Decimal("14.20"), Decimal("20")) == 71.0
    assert costs.usage_percent(Decimal("8.50"), Decimal("30")) == 28.3
    assert costs.usage_percent(Decimal("1"), None) is None


def test_limit_validation_rejects_negative_and_unknown_fields(no_database):
    admin = client("admin-token")
    assert admin.put("/admin/costs/users/user-a", json={"monthly_limit_usd": -1}).status_code == 422
    assert admin.put("/admin/costs/global", json={"monthly_limit": 5}).status_code == 422
    assert admin.put("/admin/costs/settings", json={"warning_threshold_percent": 150}).status_code == 422


# --- PostgreSQL-backed behaviour -----------------------------------------------------

DATABASE_URL = os.getenv("BUDGET_TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DATABASE_URL, reason="BUDGET_TEST_DATABASE_URL not set")
MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0004_cost_budgets.py"


@pytest.fixture
def database(monkeypatch):
    parsed = urlparse(DATABASE_URL)
    for name, value in {
        "POSTGRES_HOST": parsed.hostname, "POSTGRES_PORT": str(parsed.port or 5432),
        "POSTGRES_DB": parsed.path.lstrip("/"), "POSTGRES_USER": parsed.username,
        "POSTGRES_PASSWORD": parsed.password,
    }.items():
        monkeypatch.setenv(name, value)
    connection = psycopg2.connect(DATABASE_URL)
    connection.autocommit = True
    cursor = connection.cursor()
    cursor.execute("SELECT to_regclass('public.\"LiteLLM_VerificationToken\"') IS NOT NULL")
    if cursor.fetchone()[0]:
        pytest.fail("BUDGET_TEST_DATABASE_URL points at a real LiteLLM database; use a disposable one")
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    upgrade_sql = next(ast.literal_eval(node.value) for node in tree.body
                       if isinstance(node, ast.Assign) and node.targets[0].id == "UPGRADE_SQL")
    cursor.execute("""
        DROP SCHEMA IF EXISTS ctc_budget CASCADE;
        DROP TABLE IF EXISTS "LiteLLM_SpendLogs";
        CREATE TABLE "LiteLLM_SpendLogs" (
            request_id text PRIMARY KEY, call_type text NOT NULL DEFAULT 'acompletion',
            spend double precision NOT NULL DEFAULT 0, "startTime" timestamp(3) NOT NULL,
            model text NOT NULL DEFAULT '', model_group text DEFAULT '', custom_llm_provider text DEFAULT '',
            metadata jsonb DEFAULT '{}'::jsonb, status text);
    """)
    cursor.execute(upgrade_sql)
    yield cursor
    connection.close()


def spend(cursor, user_id, amount, *, at, model="ctc-openai", provider="openai", call_type="acompletion",
          status="success", call_id=None):
    cursor.execute(
        """INSERT INTO "LiteLLM_SpendLogs" VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)""",
        (str(uuid.uuid4()), call_type, amount, at.replace(tzinfo=None), f"{provider}/{model}", model, provider,
         json.dumps({"user_api_key_user_id": user_id, "litellm_call_id": call_id or str(uuid.uuid4())}), status),
    )


def this_month():
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), now.strftime("%Y-%m")


@needs_db
def test_admin_budget_changes_are_audited_with_previous_and_new_values(database):
    admin = client("admin-token")
    assert admin.put("/admin/costs/users/user-a", json={"monthly_limit_usd": 20}).status_code == 200
    assert admin.put("/admin/costs/users/user-a", json={"monthly_limit_usd": 30}).json()["monthly_limit_usd"] == 30
    assert admin.put("/admin/costs/users/user-a", json={"paid_access_enabled": False}).status_code == 200
    assert admin.put("/admin/costs/global", json={"monthly_limit_usd": 200}).status_code == 200
    assert admin.put("/admin/costs/settings", json={"warning_threshold_percent": 75}).status_code == 200
    assert admin.put("/admin/costs/settings", json={"default_user_monthly_limit_usd": 10}).status_code == 200
    assert admin.delete("/admin/costs/users/user-a").json() == {"reset": True}

    audit = list(reversed(admin.get("/admin/costs/audit").json()))
    assert [entry["action"] for entry in audit] == [
        "user_budget_set", "user_budget_changed", "user_paid_access_disabled", "global_budget_set",
        "warning_threshold_changed", "default_user_budget_set", "user_budget_reset",
    ]
    changed = audit[1]
    assert changed["admin_user_id"] == "admin-1" and changed["admin_email"] == "admin@example.com"
    assert changed["target_type"] == "user" and changed["target_id"] == "user-a"
    assert changed["previous_value"] == {"monthly_limit_usd": 20.0}
    assert changed["new_value"] == {"monthly_limit_usd": 30.0}
    assert audit[4]["previous_value"] == {"warning_threshold_percent": 80.0}
    assert all(entry["created_at"] for entry in audit)
    assert "key" not in json.dumps(audit).lower()
    # Unchanged values do not create noise.
    admin.put("/admin/costs/global", json={"monthly_limit_usd": 200})
    assert len(admin.get("/admin/costs/audit").json()) == len(audit)


@needs_db
def test_unknown_employee_cannot_be_given_a_budget(database):
    assert client("admin-token").put("/admin/costs/users/ghost", json={"monthly_limit_usd": 5}).status_code == 404


@needs_db
def test_overview_reports_budgets_attribution_and_status(database):
    start, month = this_month()
    at = start.replace(hour=1)
    spend(database, "user-a", 14.20, at=at, model="ctc-claude-opus", provider="openrouter")
    spend(database, "user-b", 8.50, at=at)
    spend(database, "user-b", 0.05, at=at, model="ctc-openai-image", call_type="aimage_edit")
    spend(database, "default_user_id", 1.00, at=at)  # unattributed gateway traffic
    spend(database, "user-a", 99, at=at, status="failure")
    admin = client("admin-token")
    admin.put("/admin/costs/global", json={"monthly_limit_usd": 200})
    admin.put("/admin/costs/users/user-a", json={"monthly_limit_usd": 20})
    admin.put("/admin/costs/users/user-b", json={"monthly_limit_usd": 10})

    body = admin.get("/admin/costs/overview").json()

    assert body["period"]["month"] == month and body["period"]["is_current"] is True
    assert body["global"]["spend_usd"] == pytest.approx(23.75)
    assert body["global"]["remaining_usd"] == pytest.approx(176.25)
    assert body["global"]["usage_percent"] == pytest.approx(11.9)
    assert body["global"]["status"] == "normal"
    assert body["totals"]["unattributed_spend_usd"] == pytest.approx(1.0)
    users = {row["user_id"]: row for row in body["users"]}
    assert users["user-a"]["spend_usd"] == pytest.approx(14.20)
    assert users["user-a"]["usage_percent"] == 71.0 and users["user-a"]["status"] == "normal"
    assert users["user-b"]["usage_percent"] == 85.5 and users["user-b"]["status"] == "warning"
    assert users["admin-1"]["status"] == "unlimited" and users["admin-1"]["spend_usd"] == 0
    models = {(row["model"], row["provider"]): row["spend_usd"] for row in body["by_model"]}
    assert models[("ctc-claude-opus", "openrouter")] == pytest.approx(14.20)
    assert {row["provider"] for row in body["by_provider"]} == {"openrouter", "openai"}
    kinds = {row["kind"]: row["spend_usd"] for row in body["by_kind"]}
    assert kinds["image_edit"] == pytest.approx(0.05)
    assert body["daily"][0]["spend_usd"] == pytest.approx(23.75)

    detail = admin.get("/admin/costs/users/user-b").json()
    assert {row["kind"] for row in detail["breakdown"]} == {"chat", "image_edit"}


@needs_db
def test_previous_months_remain_available_after_rollover(database):
    start, month = this_month()
    previous_month_day = start - timedelta(days=3)
    spend(database, "user-a", 12, at=previous_month_day)
    spend(database, "user-a", 2, at=start.replace(hour=2))
    admin = client("admin-token")
    admin.put("/admin/costs/users/user-a", json={"monthly_limit_usd": 10})

    current = admin.get("/admin/costs/overview").json()
    user = next(row for row in current["users"] if row["user_id"] == "user-a")
    assert user["spend_usd"] == pytest.approx(2) and user["status"] == "normal"

    previous = previous_month_day.strftime("%Y-%m")
    past = admin.get(f"/admin/costs/overview?month={previous}").json()
    assert past["period"]["is_current"] is False
    assert next(row for row in past["users"] if row["user_id"] == "user-a")["spend_usd"] == pytest.approx(12)
    history = {row["month"]: row["spend_usd"] for row in current["history"]}
    assert history[previous] == pytest.approx(12) and history[month] == pytest.approx(2)
    assert admin.get("/admin/costs/overview?month=2026-13").status_code == 422


@needs_db
def test_blocked_request_reasons_are_visible_to_admins(database):
    database.execute(
        """INSERT INTO ctc_budget.blocked_requests (user_id, user_email, reason, request_kind, model_alias,
               period, spend_usd, limit_usd) VALUES ('user-a', 'a@example.com', 'user_limit', 'image_edit',
               'ctc-openai-image', '2026-09', 20, 20)"""
    )
    rows = client("admin-token").get("/admin/costs/blocked").json()
    assert rows[0]["reason"] == "user_limit" and rows[0]["request_kind"] == "image_edit"
    assert rows[0]["spend_usd"] == 20.0
