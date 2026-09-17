"""Server-side AI cost budget enforcement.

Every paid provider call made by the AI Router is admitted here first. The
check and the in-flight hold are one PostgreSQL transaction serialized by an
advisory lock, so concurrent requests always see each other's holds instead of
the same stale balance.

Budget "used" = actual successful spend recorded by LiteLLM for the calendar
month + holds for calls LiteLLM has not recorded yet (``ctc_budget.period_usage``
defined by the Admin API migration 0004). A request is blocked once used has
reached the applicable limit. Because the exact provider cost is only known
after execution, the last admitted request can overshoot a limit by at most
its own cost; holds prevent concurrent requests multiplying that overshoot.

Routing is never altered here: Router V2 chooses the model first, then this
module only allows or blocks execution.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Protocol

from fastapi.responses import JSONResponse


logger = logging.getLogger("ctc_arch.budget")

# Arbitrary constant namespace for pg_advisory_xact_lock ("CTCBUDGT").
ADMISSION_LOCK_KEY = 0x435443425544475

KIND_CHAT = "chat"
KIND_ARTIFACT = "artifact"
KIND_IMAGE_GENERATION = "image_generation"
KIND_IMAGE_EDIT = "image_edit"

REASON_USER_LIMIT = "user_limit"
REASON_USER_DISABLED = "user_disabled"
REASON_GLOBAL_LIMIT = "global_limit"
REASON_GLOBAL_PAUSED = "global_paused"
REASON_UNAVAILABLE = "unavailable"

# Employee-facing text. It deliberately contains no amounts, limits, provider or
# database detail; administrators see the reason in the dashboard instead.
BLOCK_MESSAGES = {
    REASON_USER_LIMIT: (
        "Your monthly AI budget has been reached. Contact an administrator if "
        "additional usage is required."
    ),
    REASON_USER_DISABLED: (
        "Paid AI access is not enabled for your account. Contact an administrator "
        "if you need access."
    ),
    REASON_GLOBAL_LIMIT: (
        "The company's monthly AI budget has been reached. Paid AI requests are "
        "temporarily unavailable."
    ),
    REASON_GLOBAL_PAUSED: (
        "Paid AI requests are temporarily unavailable. Contact an administrator "
        "for details."
    ),
    REASON_UNAVAILABLE: (
        "AI requests are temporarily unavailable. Please try again shortly."
    ),
}


def _environment_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    normalized = value.strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


def _environment_decimal(name: str, default: str) -> Decimal:
    value = Decimal(os.getenv(name, default))
    if value < 0:
        raise ValueError(f"{name} must not be negative")
    return value


@dataclass(frozen=True)
class BudgetConfig:
    enabled: bool = True
    database_url: str = ""
    fail_open: bool = False
    holds_usd: dict[str, Decimal] = field(default_factory=lambda: {
        KIND_CHAT: Decimal("0.02"),
        KIND_ARTIFACT: Decimal("0.10"),
        KIND_IMAGE_GENERATION: Decimal("0.10"),
        KIND_IMAGE_EDIT: Decimal("0.10"),
    })
    free_model_aliases: frozenset[str] = frozenset()
    hold_ttl_seconds: int = 900
    completed_grace_seconds: int = 180

    @classmethod
    def from_environment(cls) -> "BudgetConfig":
        database_url = os.getenv("BUDGET_DATABASE_URL", "")
        if not database_url and os.getenv("POSTGRES_HOST"):
            database_url = (
                f"postgresql://{os.getenv('POSTGRES_USER', '')}:{os.getenv('POSTGRES_PASSWORD', '')}"
                f"@{os.getenv('POSTGRES_HOST')}:{os.getenv('POSTGRES_PORT', '5432')}"
                f"/{os.getenv('POSTGRES_DB', '')}"
            )
        free = frozenset(
            alias.strip()
            for alias in os.getenv("BUDGET_FREE_MODEL_ALIASES", "").split(",")
            if alias.strip()
        )
        return cls(
            enabled=_environment_bool("BUDGET_ENFORCEMENT_ENABLED", True),
            database_url=database_url,
            fail_open=_environment_bool("BUDGET_FAIL_OPEN", False),
            holds_usd={
                KIND_CHAT: _environment_decimal("BUDGET_HOLD_CHAT_USD", "0.02"),
                KIND_ARTIFACT: _environment_decimal("BUDGET_HOLD_ARTIFACT_USD", "0.10"),
                KIND_IMAGE_GENERATION: _environment_decimal("BUDGET_HOLD_IMAGE_USD", "0.10"),
                KIND_IMAGE_EDIT: _environment_decimal("BUDGET_HOLD_IMAGE_USD", "0.10"),
            },
            free_model_aliases=free,
            hold_ttl_seconds=int(os.getenv("BUDGET_HOLD_TTL_SECONDS", "900")),
            completed_grace_seconds=int(os.getenv("BUDGET_COMPLETED_GRACE_SECONDS", "180")),
        )


@dataclass(frozen=True)
class AdmissionRequest:
    user_id: str | None
    user_email: str | None
    kind: str
    model_alias: str | None
    request_id: str
    hold_usd: Decimal


@dataclass(frozen=True)
class Admission:
    allowed: bool
    reservation_id: str | None = None
    reason: str | None = None

    @property
    def call_id(self) -> str | None:
        """LiteLLM call id prefix that links spend rows back to this hold."""
        return self.reservation_id


class BudgetStore(Protocol):
    async def admit(self, request: AdmissionRequest) -> Admission: ...

    async def complete(
        self, reservation_id: str, *, success: bool, cost_usd: Decimal | None
    ) -> None: ...

    async def close(self) -> None: ...


class PostgresBudgetStore:
    """asyncpg implementation; the SQL definition of usage lives in PostgreSQL."""

    def __init__(self, config: BudgetConfig, *, clock=None):
        self.config = config
        self._pool = None
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def _get_pool(self):
        if self._pool is None:
            import asyncpg

            self._pool = await asyncpg.create_pool(
                self.config.database_url, min_size=1, max_size=5, command_timeout=10
            )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def admit(self, request: AdmissionRequest) -> Admission:
        now = self._clock()
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute("SELECT pg_advisory_xact_lock($1)", ADMISSION_LOCK_KEY)
                policy = await connection.fetchrow(
                    """
                    SELECT b.period, b.period_start, b.period_end,
                           s.default_user_monthly_limit_usd,
                           g.monthly_limit_usd AS global_limit,
                           COALESCE(g.paid_access_enabled, true) AS global_enabled,
                           u.monthly_limit_usd AS user_limit,
                           u.scope_key IS NOT NULL AS user_row_exists,
                           COALESCE(u.paid_access_enabled, true) AS user_enabled
                      FROM ctc_budget.settings s
                      CROSS JOIN LATERAL ctc_budget.period_bounds($1, s.period_timezone) b
                      LEFT JOIN ctc_budget.limits g
                        ON g.scope_type = 'global' AND g.scope_key = '*'
                      LEFT JOIN ctc_budget.limits u
                        ON u.scope_type = 'user' AND u.scope_key = $2
                     WHERE s.id = 1
                    """,
                    now,
                    request.user_id,
                )
                if policy is None:
                    raise RuntimeError("budget settings row is missing")

                async def usage(user_id):
                    row = await connection.fetchrow(
                        "SELECT committed_usd, in_flight_usd FROM ctc_budget.period_usage($1, $2, $3, $4, $5)",
                        user_id, policy["period_start"], policy["period_end"], now,
                        self.config.completed_grace_seconds,
                    )
                    return row["committed_usd"] + row["in_flight_usd"]

                async def block(reason, spend, limit):
                    await connection.execute(
                        """INSERT INTO ctc_budget.blocked_requests
                           (user_id, user_email, reason, request_kind, model_alias, period,
                            spend_usd, limit_usd, request_id, created_at)
                           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)""",
                        request.user_id, request.user_email, reason, request.kind,
                        request.model_alias, policy["period"], spend, limit,
                        request.request_id, now,
                    )
                    return Admission(allowed=False, reason=reason)

                if not policy["global_enabled"]:
                    return await block(REASON_GLOBAL_PAUSED, None, policy["global_limit"])
                if request.user_id and not policy["user_enabled"]:
                    return await block(REASON_USER_DISABLED, None, policy["user_limit"])

                global_limit = policy["global_limit"]
                if global_limit is not None:
                    global_used = await usage(None)
                    if global_used >= global_limit:
                        return await block(REASON_GLOBAL_LIMIT, global_used, global_limit)

                if request.user_id:
                    user_limit = (
                        policy["user_limit"]
                        if policy["user_limit"] is not None
                        else policy["default_user_monthly_limit_usd"]
                    )
                    if user_limit is not None:
                        user_used = await usage(request.user_id)
                        if user_used >= user_limit:
                            return await block(REASON_USER_LIMIT, user_used, user_limit)

                reservation_id = str(uuid.uuid4())
                await connection.execute(
                    """INSERT INTO ctc_budget.reservations
                       (id, user_id, request_kind, model_alias, request_id, hold_usd,
                        status, created_at, expires_at)
                       VALUES ($1, $2, $3, $4, $5, $6, 'active', $7, $8)""",
                    uuid.UUID(reservation_id), request.user_id, request.kind,
                    request.model_alias, request.request_id, request.hold_usd, now,
                    now + timedelta(seconds=self.config.hold_ttl_seconds),
                )
                return Admission(allowed=True, reservation_id=reservation_id)

    async def complete(
        self, reservation_id: str, *, success: bool, cost_usd: Decimal | None
    ) -> None:
        pool = await self._get_pool()
        await pool.execute(
            """UPDATE ctc_budget.reservations
                  SET status = CASE WHEN $2 THEN 'completed' ELSE 'released' END,
                      actual_cost_usd = $3,
                      completed_at = $4
                WHERE id = $1 AND status = 'active'""",
            uuid.UUID(reservation_id), success, cost_usd, self._clock(),
        )


class BudgetGuard:
    """Router-facing API. ``store=None`` means enforcement is disabled."""

    def __init__(self, config: BudgetConfig, store: BudgetStore | None):
        self.config = config
        self.store = store

    @classmethod
    def from_environment(cls) -> "BudgetGuard":
        config = BudgetConfig.from_environment()
        if not config.enabled:
            logger.warning(json.dumps({"event": "budget_enforcement_disabled"}))
            return cls(config, None)
        return cls(config, PostgresBudgetStore(config))

    async def close(self) -> None:
        if self.store is not None:
            await self.store.close()

    def is_paid(self, models: tuple[str | None, ...]) -> bool:
        """A request is free only if every model it may execute is configured free."""
        candidates = [model for model in models if model]
        return not candidates or any(
            model not in self.config.free_model_aliases for model in candidates
        )

    async def admit(
        self,
        *,
        headers,
        kind: str,
        models: tuple[str | None, ...],
        request_id: str,
    ) -> Admission:
        if self.store is None or not self.is_paid(models):
            return Admission(allowed=True)
        user_id = _clean_identity(headers.get("x-openwebui-user-id"))
        request = AdmissionRequest(
            user_id=user_id,
            user_email=_clean_identity(headers.get("x-openwebui-user-email")),
            kind=kind,
            model_alias=next((model for model in models if model), None),
            request_id=request_id,
            hold_usd=self.config.holds_usd.get(kind, Decimal("0")),
        )
        try:
            admission = await self.store.admit(request)
        except Exception as error:  # database outage or missing migration
            logger.error(json.dumps({
                "event": "budget_check_failed", "request_id": request_id,
                "error": type(error).__name__, "fail_open": self.config.fail_open,
            }))
            if self.config.fail_open:
                return Admission(allowed=True)
            return Admission(allowed=False, reason=REASON_UNAVAILABLE)
        if not admission.allowed:
            logger.warning(json.dumps({
                "event": "budget_blocked", "request_id": request_id, "user_id": user_id,
                "reason": admission.reason, "kind": kind, "model": request.model_alias,
            }))
        return admission

    async def complete(
        self, admission: Admission, *, success: bool, cost_usd: float | None = None
    ) -> None:
        if self.store is None or not admission.reservation_id:
            return
        cost = None
        if success and cost_usd is not None and cost_usd >= 0:
            cost = Decimal(str(cost_usd))
        try:
            await self.store.complete(admission.reservation_id, success=success, cost_usd=cost)
        except Exception as error:
            # The hold simply expires; never fail a user request after the fact.
            logger.error(json.dumps({
                "event": "budget_complete_failed", "reservation_id": admission.reservation_id,
                "error": type(error).__name__,
            }))


def _clean_identity(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 320 or not value.isprintable():
        return None
    return value


def blocked_response(admission: Admission) -> JSONResponse:
    reason = admission.reason or REASON_UNAVAILABLE
    return JSONResponse(
        status_code=503 if reason == REASON_UNAVAILABLE else 402,
        content={
            "error": {
                "message": BLOCK_MESSAGES.get(reason, BLOCK_MESSAGES[REASON_UNAVAILABLE]),
                "type": "ctc_budget_exceeded" if reason != REASON_UNAVAILABLE else "ctc_budget_unavailable",
                "code": reason,
            }
        },
    )

