"""AI Costs & Limits: administrator reporting, budget configuration and audit.

Reporting reads LiteLLM's spend logs (actual provider cost per successful call)
and the `ctc_budget` schema. Enforcement lives in the AI Router; both use the
same SQL definition of budget usage (`ctc_budget.period_usage`).

Every route requires the Open WebUI administrator role, checked server-side.
Every configuration change writes an audit row in the same transaction.
"""

import json
import re
from contextlib import closing, contextmanager
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from auth import require_admin_user
from collaboration import _connection, _dict_cursor
from database import get_openwebui_users


router = APIRouter(
    prefix="/admin/costs",
    tags=["costs-admin"],
    dependencies=[Depends(require_admin_user)],
)

MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MAX_LIMIT_USD = Decimal("1000000")
# Must match BUDGET_COMPLETED_GRACE_SECONDS in the AI Router.
COMPLETED_GRACE_SECONDS = 180

# Employees' spend is attributed by LiteLLM from the X-OpenWebUI-User-Id header.
USER_ID_SQL = "NULLIF(NULLIF(s.metadata->>'user_api_key_user_id', ''), 'default_user_id')"
KIND_SQL = """COALESCE(r.request_kind, CASE s.call_type
    WHEN 'aimage_generation' THEN 'image_generation'
    WHEN 'image_generation' THEN 'image_generation'
    WHEN 'aimage_edit' THEN 'image_edit'
    WHEN 'image_edit' THEN 'image_edit'
    ELSE 'chat' END)"""
SPEND_FROM_SQL = """
    FROM "LiteLLM_SpendLogs" s
    LEFT JOIN ctc_budget.reservations r
      ON r.id::text = left(s.metadata->>'litellm_call_id', 36)
    WHERE s."startTime" >= (%(start)s::timestamptz AT TIME ZONE 'UTC')
      AND s."startTime" < (%(end)s::timestamptz AT TIME ZONE 'UTC')
      AND s.status = 'success'
"""


@contextmanager
def _transaction():
    """One connection and transaction per call: commit on success, roll back on error."""
    with closing(_connection()) as connection:
        try:
            with _dict_cursor(connection) as cursor:
                yield cursor
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def _money(value) -> Optional[float]:
    if value is None:
        return None
    return float(Decimal(value).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def budget_status(used, limit, warning_threshold_percent, *, enabled=True):
    """Text status shown next to every budget (never colour alone)."""
    if not enabled:
        return "disabled"
    if limit is None:
        return "unlimited"
    used = Decimal(used)
    limit = Decimal(limit)
    if used >= limit:
        return "blocked"
    if used * 100 >= limit * Decimal(warning_threshold_percent):
        return "warning"
    return "normal"


def usage_percent(used, limit):
    if limit is None:
        return None
    limit = Decimal(limit)
    if limit == 0:
        return 100.0
    return round(float(Decimal(used) * 100 / limit), 1)


def _budget_view(committed, in_flight, limit, threshold, *, enabled=True):
    used = Decimal(committed) + Decimal(in_flight)
    return {
        "monthly_limit_usd": _money(limit),
        "spend_usd": _money(committed),
        "in_flight_usd": _money(in_flight),
        "used_usd": _money(used),
        "remaining_usd": None if limit is None else _money(max(Decimal(limit) - used, Decimal(0))),
        "usage_percent": usage_percent(used, limit),
        "status": budget_status(used, limit, threshold, enabled=enabled),
    }


def _period(cursor, month):
    cursor.execute("SELECT * FROM ctc_budget.settings WHERE id = 1")
    settings = cursor.fetchone()
    if settings is None:
        raise HTTPException(status_code=503, detail="Budget settings are not initialised")
    timezone_name = settings["period_timezone"]
    if month is None:
        cursor.execute(
            "SELECT * FROM ctc_budget.period_bounds(now(), %s)", (timezone_name,)
        )
    else:
        if not MONTH_PATTERN.match(month):
            raise HTTPException(status_code=422, detail="month must use the YYYY-MM format")
        cursor.execute(
            """SELECT * FROM ctc_budget.period_bounds(
                   ((%s || '-15 12:00')::timestamp AT TIME ZONE %s), %s)""",
            (month, timezone_name, timezone_name),
        )
    bounds = cursor.fetchone()
    cursor.execute(
        "SELECT period FROM ctc_budget.period_bounds(now(), %s)", (timezone_name,)
    )
    current = cursor.fetchone()["period"]
    return settings, {
        "month": bounds["period"],
        "start": bounds["period_start"].isoformat(),
        "end": bounds["period_end"].isoformat(),
        "timezone": timezone_name,
        "is_current": bounds["period"] == current,
        "_start": bounds["period_start"],
        "_end": bounds["period_end"],
    }


def _usage(cursor, user_id, period):
    cursor.execute(
        "SELECT committed_usd, in_flight_usd FROM ctc_budget.period_usage(%s, %s, %s, now(), %s)",
        (user_id, period["_start"], period["_end"], COMPLETED_GRACE_SECONDS),
    )
    row = cursor.fetchone()
    return row["committed_usd"], row["in_flight_usd"]


def _public_period(period):
    return {key: value for key, value in period.items() if not key.startswith("_")}


def _load_users(request):
    try:
        return get_openwebui_users(request.state.openwebui_token)
    except Exception as error:
        raise HTTPException(status_code=503, detail="Open WebUI user service unavailable") from error


@router.get("/overview")
def cost_overview(request: Request, month: Optional[str] = Query(default=None)):
    users = _load_users(request)
    with _transaction() as cursor:
        settings, period = _period(cursor, month)
        threshold = settings["warning_threshold_percent"]
        default_limit = settings["default_user_monthly_limit_usd"]
        params = {"start": period["_start"], "end": period["_end"], "tz": settings["period_timezone"]}

        cursor.execute(
            "SELECT monthly_limit_usd, paid_access_enabled FROM ctc_budget.limits "
            "WHERE scope_type = 'global' AND scope_key = '*'"
        )
        global_row = cursor.fetchone() or {"monthly_limit_usd": None, "paid_access_enabled": True}
        committed, in_flight = _usage(cursor, None, period)
        global_view = {
            **_budget_view(committed, in_flight, global_row["monthly_limit_usd"], threshold,
                           enabled=global_row["paid_access_enabled"]),
            "paid_access_enabled": global_row["paid_access_enabled"],
        }

        cursor.execute(
            f"SELECT COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend {SPEND_FROM_SQL}", params
        )
        totals = cursor.fetchone()

        cursor.execute(
            f"""SELECT to_char(date_trunc('day', (s."startTime" AT TIME ZONE 'UTC') AT TIME ZONE %(tz)s),
                               'YYYY-MM-DD') AS day,
                       COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                {SPEND_FROM_SQL} GROUP BY 1 ORDER BY 1""",
            params,
        )
        daily = [
            {"date": row["day"], "requests": row["requests"], "spend_usd": _money(row["spend"])}
            for row in cursor.fetchall()
        ]

        cursor.execute(
            f"""SELECT COALESCE(NULLIF(s.model_group, ''), NULLIF(s.model, ''), 'unknown-model') AS model,
                       COALESCE(NULLIF(s.custom_llm_provider, ''), 'unattributed') AS provider,
                       COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                {SPEND_FROM_SQL} GROUP BY 1, 2 ORDER BY spend DESC, requests DESC""",
            params,
        )
        by_model = [
            {"model": row["model"], "provider": row["provider"], "requests": row["requests"],
             "spend_usd": _money(row["spend"])}
            for row in cursor.fetchall()
        ]
        providers = {}
        for item in by_model:
            entry = providers.setdefault(item["provider"], {"provider": item["provider"], "requests": 0, "spend": Decimal(0)})
            entry["requests"] += item["requests"]
            entry["spend"] += Decimal(str(item["spend_usd"]))
        by_provider = sorted(
            ({"provider": p["provider"], "requests": p["requests"], "spend_usd": _money(p["spend"])}
             for p in providers.values()),
            key=lambda item: (-item["spend_usd"], item["provider"]),
        )

        cursor.execute(
            f"""SELECT {KIND_SQL} AS kind, COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                {SPEND_FROM_SQL} GROUP BY 1 ORDER BY spend DESC""",
            params,
        )
        by_kind = [
            {"kind": row["kind"], "requests": row["requests"], "spend_usd": _money(row["spend"])}
            for row in cursor.fetchall()
        ]

        cursor.execute(
            f"""SELECT {USER_ID_SQL} AS user_id, COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                {SPEND_FROM_SQL} GROUP BY 1""",
            params,
        )
        spend_by_user = {row["user_id"]: row for row in cursor.fetchall()}

        cursor.execute(
            "SELECT scope_key, monthly_limit_usd, paid_access_enabled, updated_at "
            "FROM ctc_budget.limits WHERE scope_type = 'user'"
        )
        user_limits = {row["scope_key"]: row for row in cursor.fetchall()}

        known_ids = {user["id"] for user in users}
        user_rows = []
        for user in users:
            limit_row = user_limits.get(user["id"])
            explicit = limit_row["monthly_limit_usd"] if limit_row else None
            effective = explicit if explicit is not None else default_limit
            enabled = limit_row["paid_access_enabled"] if limit_row else True
            committed_user, in_flight_user = _usage(cursor, user["id"], period)
            spend_row = spend_by_user.get(user["id"])
            user_rows.append({
                "user_id": user["id"],
                "name": user.get("name"),
                "email": user.get("email"),
                "role": user.get("role"),
                "requests": spend_row["requests"] if spend_row else 0,
                "limit_source": "user" if explicit is not None else ("default" if default_limit is not None else "none"),
                "explicit_limit_usd": _money(explicit),
                "paid_access_enabled": enabled,
                **_budget_view(committed_user, in_flight_user, effective, threshold, enabled=enabled),
            })
        user_rows.sort(key=lambda row: (-(row["spend_usd"] or 0), (row["name"] or row["email"] or "").casefold()))

        unattributed = sum(
            (Decimal(row["spend"]) for user_id, row in spend_by_user.items() if user_id not in known_ids),
            Decimal(0),
        )
        unattributed_requests = sum(
            row["requests"] for user_id, row in spend_by_user.items() if user_id not in known_ids
        )

        cursor.execute(
            """SELECT to_char(date_trunc('month', (s."startTime" AT TIME ZONE 'UTC') AT TIME ZONE %(tz)s),
                              'YYYY-MM') AS month,
                      COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                 FROM "LiteLLM_SpendLogs" s
                WHERE s.status = 'success'
                  AND s."startTime" >= ((%(end)s::timestamptz - interval '12 months') AT TIME ZONE 'UTC')
                  AND s."startTime" < (%(end)s::timestamptz AT TIME ZONE 'UTC')
                GROUP BY 1 ORDER BY 1""",
            params,
        )
        history = [
            {"month": row["month"], "requests": row["requests"], "spend_usd": _money(row["spend"])}
            for row in cursor.fetchall()
        ]

    return {
        "period": _public_period(period),
        "settings": _settings_view(settings),
        "global": global_view,
        "totals": {
            "requests": totals["requests"],
            "spend_usd": _money(totals["spend"]),
            "unattributed_spend_usd": _money(unattributed),
            "unattributed_requests": unattributed_requests,
        },
        "daily": daily,
        "by_model": by_model,
        "by_provider": by_provider,
        "by_kind": by_kind,
        "users": user_rows,
        "history": history,
    }


@router.get("/users/{user_id}")
def user_cost_detail(user_id: str, month: Optional[str] = Query(default=None)):
    with _transaction() as cursor:
        settings, period = _period(cursor, month)
        params = {"start": period["_start"], "end": period["_end"], "tz": settings["period_timezone"], "user": user_id}
        user_filter = f" AND {USER_ID_SQL} = %(user)s"
        cursor.execute(
            f"""SELECT COALESCE(NULLIF(s.model_group, ''), NULLIF(s.model, ''), 'unknown-model') AS model,
                       COALESCE(NULLIF(s.custom_llm_provider, ''), 'unattributed') AS provider,
                       {KIND_SQL} AS kind,
                       COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                {SPEND_FROM_SQL}{user_filter} GROUP BY 1, 2, 3 ORDER BY spend DESC""",
            params,
        )
        breakdown = [
            {"model": row["model"], "provider": row["provider"], "kind": row["kind"],
             "requests": row["requests"], "spend_usd": _money(row["spend"])}
            for row in cursor.fetchall()
        ]
        cursor.execute(
            f"""SELECT to_char(date_trunc('day', (s."startTime" AT TIME ZONE 'UTC') AT TIME ZONE %(tz)s),
                               'YYYY-MM-DD') AS day,
                       COUNT(*) AS requests, COALESCE(SUM(s.spend), 0) AS spend
                {SPEND_FROM_SQL}{user_filter} GROUP BY 1 ORDER BY 1""",
            params,
        )
        daily = [
            {"date": row["day"], "requests": row["requests"], "spend_usd": _money(row["spend"])}
            for row in cursor.fetchall()
        ]
        cursor.execute(
            """SELECT id, reason, request_kind, model_alias, period, spend_usd, limit_usd, created_at
                 FROM ctc_budget.blocked_requests WHERE user_id = %s
                ORDER BY created_at DESC LIMIT 20""",
            (user_id,),
        )
        blocks = [_blocked_view(row) for row in cursor.fetchall()]
    return {"user_id": user_id, "period": _public_period(period), "breakdown": breakdown,
            "daily": daily, "recent_blocks": blocks}


def _blocked_view(row):
    return {
        "id": row["id"],
        "user_id": row.get("user_id"),
        "user_email": row.get("user_email"),
        "reason": row["reason"],
        "request_kind": row["request_kind"],
        "model_alias": row["model_alias"],
        "period": row["period"],
        "spend_usd": _money(row["spend_usd"]),
        "limit_usd": _money(row["limit_usd"]),
        "created_at": row["created_at"].isoformat(),
    }


@router.get("/blocked")
def blocked_requests(limit: int = Query(default=50, ge=1, le=500)):
    with _transaction() as cursor:
        cursor.execute(
            "SELECT * FROM ctc_budget.blocked_requests ORDER BY created_at DESC, id DESC LIMIT %s", (limit,)
        )
        return [_blocked_view(row) for row in cursor.fetchall()]


@router.get("/audit")
def audit_log(limit: int = Query(default=100, ge=1, le=500)):
    with _transaction() as cursor:
        cursor.execute("SELECT * FROM ctc_budget.audit_log ORDER BY created_at DESC, id DESC LIMIT %s", (limit,))
        return [
            {
                "id": row["id"], "admin_user_id": row["admin_user_id"], "admin_email": row["admin_email"],
                "action": row["action"], "target_type": row["target_type"], "target_id": row["target_id"],
                "previous_value": row["previous_value"], "new_value": row["new_value"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in cursor.fetchall()
        ]


# --- configuration -----------------------------------------------------------------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_limit(value):
    if value is None:
        return None
    value = Decimal(str(value))
    if value < 0 or value > MAX_LIMIT_USD:
        raise ValueError("monthly limit must be between 0 and 1,000,000 USD")
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


class SettingsUpdate(_Strict):
    warning_threshold_percent: Optional[float] = Field(default=None, gt=0, le=100)
    default_user_monthly_limit_usd: Optional[float] = None

    _limit = field_validator("default_user_monthly_limit_usd")(_validate_limit)


class LimitUpdate(_Strict):
    monthly_limit_usd: Optional[float] = None
    paid_access_enabled: Optional[bool] = None

    _limit = field_validator("monthly_limit_usd")(_validate_limit)


def _settings_view(row):
    return {
        "warning_threshold_percent": float(row["warning_threshold_percent"]),
        "default_user_monthly_limit_usd": _money(row["default_user_monthly_limit_usd"]),
        "period_timezone": row["period_timezone"],
        "version": row["version"],
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


def _audit(cursor, admin, action, target_type, target_id, previous, new):
    cursor.execute(
        """INSERT INTO ctc_budget.audit_log
           (admin_user_id, admin_email, action, target_type, target_id, previous_value, new_value)
           VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)""",
        (str(admin["id"]), admin.get("email"), action, target_type, target_id,
         _json(previous), _json(new)),
    )


def _json(value):
    return None if value is None else json.dumps(value)


def _limit_action(prefix, previous, new):
    if previous is None and new is not None:
        return f"{prefix}_budget_set"
    if previous is not None and new is None:
        return f"{prefix}_budget_removed"
    return f"{prefix}_budget_changed"


@router.put("/settings")
def update_settings(body: SettingsUpdate, admin=Depends(require_admin_user)):
    changes = body.model_fields_set
    if not changes:
        raise HTTPException(status_code=422, detail="No settings supplied")
    with _transaction() as cursor:
        cursor.execute("SELECT * FROM ctc_budget.settings WHERE id = 1 FOR UPDATE")
        current = cursor.fetchone()
        if current is None:
            raise HTTPException(status_code=503, detail="Budget settings are not initialised")
        threshold = current["warning_threshold_percent"]
        default_limit = current["default_user_monthly_limit_usd"]
        if "warning_threshold_percent" in changes:
            if body.warning_threshold_percent is None:
                raise HTTPException(status_code=422, detail="warning_threshold_percent cannot be null")
            new_threshold = Decimal(str(body.warning_threshold_percent)).quantize(Decimal("0.01"))
            if new_threshold != threshold:
                _audit(cursor, admin, "warning_threshold_changed", "settings", "warning_threshold_percent",
                       {"warning_threshold_percent": float(threshold)},
                       {"warning_threshold_percent": float(new_threshold)})
                threshold = new_threshold
        if "default_user_monthly_limit_usd" in changes:
            new_default = body.default_user_monthly_limit_usd
            if new_default != default_limit:
                _audit(cursor, admin, _limit_action("default_user", default_limit, new_default), "settings",
                       "default_user_monthly_limit_usd",
                       {"monthly_limit_usd": _money(default_limit)}, {"monthly_limit_usd": _money(new_default)})
                default_limit = new_default
        cursor.execute(
            """UPDATE ctc_budget.settings
                  SET warning_threshold_percent = %s, default_user_monthly_limit_usd = %s,
                      version = version + 1, updated_at = now(), updated_by = %s
                WHERE id = 1 RETURNING *""",
            (threshold, default_limit, str(admin["id"])),
        )
        return _settings_view(cursor.fetchone())


def _update_limit(cursor, admin, scope_type, scope_key, body: LimitUpdate):
    changes = body.model_fields_set
    if not changes:
        raise HTTPException(status_code=422, detail="No budget fields supplied")
    if "paid_access_enabled" in changes and body.paid_access_enabled is None:
        raise HTTPException(status_code=422, detail="paid_access_enabled cannot be null")
    cursor.execute(
        """INSERT INTO ctc_budget.limits (scope_type, scope_key, updated_by)
           VALUES (%s, %s, %s) ON CONFLICT (scope_type, scope_key) DO NOTHING
           RETURNING scope_key""",
        (scope_type, scope_key, str(admin["id"])),
    )
    created = cursor.fetchone() is not None
    cursor.execute(
        "SELECT * FROM ctc_budget.limits WHERE scope_type = %s AND scope_key = %s FOR UPDATE",
        (scope_type, scope_key),
    )
    current = cursor.fetchone()
    limit = current["monthly_limit_usd"]
    enabled = current["paid_access_enabled"]
    prefix = "global" if scope_type == "global" else "user"
    if "monthly_limit_usd" in changes and body.monthly_limit_usd != limit:
        _audit(cursor, admin, _limit_action(prefix, limit, body.monthly_limit_usd), scope_type, scope_key,
               {"monthly_limit_usd": _money(limit)} if not created else None,
               {"monthly_limit_usd": _money(body.monthly_limit_usd)})
        limit = body.monthly_limit_usd
    if "paid_access_enabled" in changes and body.paid_access_enabled != enabled:
        action = f"{prefix}_paid_access_{'enabled' if body.paid_access_enabled else 'disabled'}"
        _audit(cursor, admin, action, scope_type, scope_key,
               {"paid_access_enabled": enabled}, {"paid_access_enabled": body.paid_access_enabled})
        enabled = body.paid_access_enabled
    cursor.execute(
        """UPDATE ctc_budget.limits
              SET monthly_limit_usd = %s, paid_access_enabled = %s, version = version + 1,
                  updated_at = now(), updated_by = %s
            WHERE scope_type = %s AND scope_key = %s RETURNING *""",
        (limit, enabled, str(admin["id"]), scope_type, scope_key),
    )
    row = cursor.fetchone()
    return {
        "scope_type": row["scope_type"], "scope_key": row["scope_key"],
        "monthly_limit_usd": _money(row["monthly_limit_usd"]),
        "paid_access_enabled": row["paid_access_enabled"], "version": row["version"],
    }


@router.put("/global")
def update_global_budget(body: LimitUpdate, admin=Depends(require_admin_user)):
    with _transaction() as cursor:
        return _update_limit(cursor, admin, "global", "*", body)


@router.put("/users/{user_id}")
def update_user_budget(user_id: str, body: LimitUpdate, request: Request, admin=Depends(require_admin_user)):
    if user_id not in {user["id"] for user in _load_users(request)}:
        raise HTTPException(status_code=404, detail="Employee not found")
    with _transaction() as cursor:
        return _update_limit(cursor, admin, "user", user_id, body)


@router.delete("/users/{user_id}")
def reset_user_budget(user_id: str, admin=Depends(require_admin_user)):
    """Remove the employee override: default budget and paid access apply again."""
    with _transaction() as cursor:
        cursor.execute(
            "DELETE FROM ctc_budget.limits WHERE scope_type = 'user' AND scope_key = %s RETURNING *",
            (user_id,),
        )
        previous = cursor.fetchone()
        if previous is None:
            return {"reset": False}
        _audit(cursor, admin, "user_budget_reset", "user", user_id,
               {"monthly_limit_usd": _money(previous["monthly_limit_usd"]),
                "paid_access_enabled": previous["paid_access_enabled"]},
               None)
        return {"reset": True}
