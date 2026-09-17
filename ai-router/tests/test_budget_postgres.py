"""PostgreSQL budget semantics against a disposable database.

Runs only when BUDGET_TEST_DATABASE_URL points at a throwaway PostgreSQL
instance (the schema is dropped and recreated per test), e.g.:

    docker run -d --rm --name ctc-budget-test-pg -e POSTGRES_PASSWORD=budgettest \
      -e POSTGRES_USER=budgettest -e POSTGRES_DB=budgettest -p 127.0.0.1:55432:5432 postgres
    BUDGET_TEST_DATABASE_URL=postgresql://budgettest:budgettest@127.0.0.1:55432/budgettest

The `ctc_budget` schema comes from the real Admin API migration 0004, and a
minimal "LiteLLM_SpendLogs" table stands in for LiteLLM's.
"""
import ast
import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

from router.budget import (
    KIND_ARTIFACT,
    KIND_CHAT,
    REASON_GLOBAL_LIMIT,
    REASON_GLOBAL_PAUSED,
    REASON_USER_DISABLED,
    REASON_USER_LIMIT,
    AdmissionRequest,
    BudgetConfig,
    BudgetGuard,
    PostgresBudgetStore,
)

asyncpg = pytest.importorskip("asyncpg")
DATABASE_URL = os.getenv("BUDGET_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="BUDGET_TEST_DATABASE_URL not set")

MIGRATION = Path(__file__).resolve().parents[2] / "admin-api" / "migrations" / "versions" / "0004_cost_budgets.py"

SPEND_LOGS_STUB = """
    DROP SCHEMA IF EXISTS ctc_budget CASCADE;
    DROP TABLE IF EXISTS "LiteLLM_SpendLogs";
    CREATE TABLE "LiteLLM_SpendLogs" (
        request_id text PRIMARY KEY,
        call_type text NOT NULL DEFAULT 'acompletion',
        spend double precision NOT NULL DEFAULT 0,
        "startTime" timestamp(3) NOT NULL,
        model text NOT NULL DEFAULT '',
        model_group text DEFAULT '',
        custom_llm_provider text DEFAULT '',
        metadata jsonb DEFAULT '{}'::jsonb,
        status text
    );
"""


def migration_sql() -> str:
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "UPGRADE_SQL":
            return ast.literal_eval(node.value)
    raise AssertionError("UPGRADE_SQL not found in migration 0004")


SEPT = datetime(2026, 9, 17, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest_asyncio.fixture
async def db():
    connection = await asyncpg.connect(DATABASE_URL)
    # Refuse to touch a real platform database: only the stub table may exist.
    if await connection.fetchval("SELECT to_regclass('public.\"LiteLLM_VerificationToken\"') IS NOT NULL"):
        await connection.close()
        pytest.fail("BUDGET_TEST_DATABASE_URL points at a real LiteLLM database; use a disposable one")
    await connection.execute(SPEND_LOGS_STUB)
    await connection.execute(migration_sql())
    yield connection
    await connection.close()


@pytest_asyncio.fixture
async def store():
    clock = Clock(SEPT)
    instance = PostgresBudgetStore(BudgetConfig(database_url=DATABASE_URL), clock=clock)
    instance.clock = clock
    yield instance
    await instance.close()


async def add_spend(db, *, user_id, spend, at=SEPT, model="ctc-openai", provider="openai",
                    status="success", call_id=None, call_type="acompletion"):
    metadata = {"user_api_key_user_id": user_id or "default_user_id",
                "litellm_call_id": call_id or str(uuid.uuid4())}
    await db.execute(
        """INSERT INTO "LiteLLM_SpendLogs" (request_id, call_type, spend, "startTime", model, model_group,
               custom_llm_provider, metadata, status)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9)""",
        f"row-{uuid.uuid4()}", call_type, spend, at.astimezone(timezone.utc).replace(tzinfo=None),
        f"{provider}/{model}", model, provider, json.dumps(metadata), status,
    )


async def set_limit(db, scope_type, key, limit, enabled=True):
    await db.execute(
        """INSERT INTO ctc_budget.limits (scope_type, scope_key, monthly_limit_usd, paid_access_enabled)
           VALUES ($1, $2, $3, $4)
           ON CONFLICT (scope_type, scope_key) DO UPDATE
             SET monthly_limit_usd = EXCLUDED.monthly_limit_usd,
                 paid_access_enabled = EXCLUDED.paid_access_enabled""",
        scope_type, key, None if limit is None else Decimal(str(limit)), enabled,
    )


def request(user_id="user-a", kind=KIND_CHAT, hold="0.02"):
    return AdmissionRequest(user_id=user_id, user_email=f"{user_id}@example.com", kind=kind,
                            model_alias="ctc-openai", request_id=str(uuid.uuid4()), hold_usd=Decimal(hold))


async def complete(store, admission, cost=None, success=True):
    await store.complete(admission.reservation_id, success=success,
                         cost_usd=None if cost is None else Decimal(str(cost)))


@pytest.mark.asyncio
async def test_no_limits_configured_allows_and_records_hold(db, store):
    admission = await store.admit(request())
    assert admission.allowed and admission.reservation_id
    row = await db.fetchrow("SELECT * FROM ctc_budget.reservations")
    assert row["status"] == "active" and row["user_id"] == "user-a"


@pytest.mark.asyncio
async def test_below_user_and_global_limits_is_allowed(db, store):
    await set_limit(db, "global", "*", 200)
    await set_limit(db, "user", "user-a", 20)
    await add_spend(db, user_id="user-a", spend=14.20)
    assert (await store.admit(request())).allowed


@pytest.mark.asyncio
async def test_user_at_hard_limit_is_blocked_and_reason_recorded(db, store):
    await set_limit(db, "user", "user-a", 20)
    await add_spend(db, user_id="user-a", spend=20.00)

    admission = await store.admit(request())

    assert not admission.allowed and admission.reason == REASON_USER_LIMIT
    assert await db.fetchval("SELECT count(*) FROM ctc_budget.reservations") == 0
    blocked = await db.fetchrow("SELECT * FROM ctc_budget.blocked_requests")
    assert blocked["reason"] == REASON_USER_LIMIT and blocked["user_id"] == "user-a"
    assert blocked["period"] == "2026-09"
    assert blocked["spend_usd"] == Decimal("20") and blocked["limit_usd"] == Decimal("20")
    # Another employee is unaffected by user-a's limit.
    assert (await store.admit(request("user-b"))).allowed


@pytest.mark.asyncio
async def test_global_hard_limit_blocks_every_employee_and_unattributed_calls(db, store):
    await set_limit(db, "global", "*", 5)
    await add_spend(db, user_id="user-a", spend=3)
    await add_spend(db, user_id=None, spend=2)  # system/benchmark traffic still counts company-wide

    for user in ("user-a", "user-b", None):
        admission = await store.admit(request(user))
        assert not admission.allowed and admission.reason == REASON_GLOBAL_LIMIT


@pytest.mark.asyncio
async def test_default_user_limit_applies_and_explicit_override_wins(db, store):
    await db.execute("UPDATE ctc_budget.settings SET default_user_monthly_limit_usd = 1")
    await add_spend(db, user_id="user-a", spend=1)
    assert (await store.admit(request())).reason == REASON_USER_LIMIT
    await set_limit(db, "user", "user-a", 30)
    assert (await store.admit(request())).allowed


@pytest.mark.asyncio
async def test_changing_user_budget_changes_enforcement(db, store):
    await set_limit(db, "user", "user-a", 0.50)
    await add_spend(db, user_id="user-a", spend=0.50)
    assert not (await store.admit(request())).allowed
    await set_limit(db, "user", "user-a", 1.00)
    assert (await store.admit(request())).allowed
    await set_limit(db, "user", "user-a", 0.10)
    assert not (await store.admit(request())).allowed


@pytest.mark.asyncio
async def test_disabled_user_and_paused_company_are_blocked_without_limits(db, store):
    await set_limit(db, "user", "user-a", None, enabled=False)
    assert (await store.admit(request())).reason == REASON_USER_DISABLED
    assert (await store.admit(request("user-b"))).allowed
    await set_limit(db, "global", "*", None, enabled=False)
    assert (await store.admit(request("user-b"))).reason == REASON_GLOBAL_PAUSED


@pytest.mark.asyncio
async def test_month_rollover_starts_a_new_period_without_deleting_history(db, store):
    await set_limit(db, "user", "user-a", 10)
    august = datetime(2026, 8, 31, 23, 59, tzinfo=timezone.utc)
    await add_spend(db, user_id="user-a", spend=10, at=august)

    store.clock.now = august + timedelta(seconds=30)
    assert (await store.admit(request())).reason == REASON_USER_LIMIT

    store.clock.now = datetime(2026, 9, 1, 0, 0, 5, tzinfo=timezone.utc)
    assert (await store.admit(request())).allowed
    assert await db.fetchval('SELECT count(*) FROM "LiteLLM_SpendLogs"') == 1
    assert await db.fetchval("SELECT count(*) FROM ctc_budget.blocked_requests WHERE period = '2026-08'") == 1


@pytest.mark.asyncio
async def test_period_follows_configured_timezone(db, store):
    await db.execute("UPDATE ctc_budget.settings SET period_timezone = 'Asia/Beirut'")
    await set_limit(db, "user", "user-a", 10)
    # 2026-08-31 22:30 UTC is already 2026-09-01 01:30 in Beirut (UTC+3).
    await add_spend(db, user_id="user-a", spend=10, at=datetime(2026, 8, 31, 22, 30, tzinfo=timezone.utc))
    store.clock.now = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)
    assert (await store.admit(request())).reason == REASON_USER_LIMIT


@pytest.mark.asyncio
async def test_spend_is_attributed_per_user(db, store):
    await set_limit(db, "user", "user-a", 5)
    await set_limit(db, "user", "user-b", 5)
    await add_spend(db, user_id="user-b", spend=5, model="ctc-claude-opus", provider="openrouter")
    await add_spend(db, user_id="user-a", spend=4.99)
    await add_spend(db, user_id="user-a", spend=50, status="failure")  # failures never count

    assert (await store.admit(request("user-a"))).allowed
    assert (await store.admit(request("user-b"))).reason == REASON_USER_LIMIT
    usage = await db.fetchrow(
        "SELECT * FROM ctc_budget.period_usage('user-b', $1, $2, $3, 180)",
        datetime(2026, 9, 1, tzinfo=timezone.utc), datetime(2026, 10, 1, tzinfo=timezone.utc), SEPT,
    )
    assert usage["committed_usd"] == Decimal("5")


@pytest.mark.asyncio
async def test_hold_counts_until_litellm_records_the_call_then_is_not_double_counted(db, store):
    await set_limit(db, "user", "user-a", 1)
    first = await store.admit(request(hold="0.60"))
    await complete(store, first, cost="0.70")

    async def used():
        row = await db.fetchrow(
            "SELECT committed_usd + in_flight_usd AS used FROM ctc_budget.period_usage('user-a', $1, $2, $3, 180)",
            datetime(2026, 9, 1, tzinfo=timezone.utc), datetime(2026, 10, 1, tzinfo=timezone.utc), SEPT,
        )
        return row["used"]

    assert await used() == Decimal("0.70")  # actual cost, spend row not written yet
    await add_spend(db, user_id="user-a", spend=0.70, call_id=f"{first.reservation_id}.1")
    assert await used() == Decimal("0.70")  # now from LiteLLM only, never 1.40


@pytest.mark.asyncio
async def test_artifact_and_narration_calls_each_count_exactly_once(db, store):
    artifact = await store.admit(request(kind=KIND_ARTIFACT, hold="0.10"))
    narration = await store.admit(request(kind=KIND_CHAT, hold="0.02"))
    await complete(store, artifact, cost="0.30")
    await complete(store, narration, cost="0.01")
    await add_spend(db, user_id="user-a", spend=0.30, call_id=artifact.reservation_id)
    await add_spend(db, user_id="user-a", spend=0.01, call_id=f"{narration.reservation_id}.1")
    row = await db.fetchrow(
        "SELECT * FROM ctc_budget.period_usage('user-a', $1, $2, $3, 180)",
        datetime(2026, 9, 1, tzinfo=timezone.utc), datetime(2026, 10, 1, tzinfo=timezone.utc), SEPT,
    )
    assert row["committed_usd"] == Decimal("0.31") and row["in_flight_usd"] == 0


@pytest.mark.asyncio
async def test_released_expired_and_stale_holds_stop_counting(db, store):
    await set_limit(db, "user", "user-a", Decimal("0.02"))
    failed = await store.admit(request())
    assert not (await store.admit(request())).allowed  # the active hold consumes the budget
    await complete(store, failed, success=False)
    assert (await store.admit(request())).allowed  # released failure no longer counts
    store.clock.now = SEPT + timedelta(seconds=901)  # active hold TTL (900s) passed
    assert (await store.admit(request())).allowed


@pytest.mark.asyncio
async def test_concurrent_requests_cannot_all_spend_the_same_remaining_balance(db):
    await set_limit(db, "user", "user-a", Decimal("0.10"))
    await add_spend(db, user_id="user-a", spend=0.04)  # 0.06 remaining = three 0.02 holds
    stores = [PostgresBudgetStore(BudgetConfig(database_url=DATABASE_URL), clock=Clock(SEPT)) for _ in range(4)]
    try:
        results = await asyncio.gather(*[
            stores[index % 4].admit(request(hold="0.02")) for index in range(20)
        ])
    finally:
        for instance in stores:
            await instance.close()
    assert sum(result.allowed for result in results) == 3
    assert sum(result.reason == REASON_USER_LIMIT for result in results) == 17


@pytest.mark.asyncio
async def test_router_blocks_before_provider_with_real_postgres_store(db, store):
    from router.config import Settings
    from router.executor import LiteLLMExecutor
    from router.main import image_generations
    from starlette.requests import Request

    await set_limit(db, "user", "employee-9", 0)
    calls = []
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={})))
    settings = Settings(router_internal_api_key="k", litellm_base_url="http://litellm.test/v1")
    app = SimpleNamespace(state=SimpleNamespace(
        settings=settings, executor=LiteLLMExecutor(settings, client=client),
        budget_guard=BudgetGuard(BudgetConfig(database_url=DATABASE_URL), store),
    ))
    body = json.dumps({"prompt": "facade"}).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {"type": "http", "method": "POST", "path": "/v1/images/generations", "app": app, "headers": [
        (b"authorization", b"Bearer k"), (b"content-type", b"application/json"),
        (b"x-openwebui-user-id", b"employee-9"),
    ]}
    response = await image_generations(Request(scope, receive))
    assert response.status_code == 402 and calls == []
    assert await db.fetchval("SELECT request_kind FROM ctc_budget.blocked_requests") == "image_generation"
    await client.aclose()
