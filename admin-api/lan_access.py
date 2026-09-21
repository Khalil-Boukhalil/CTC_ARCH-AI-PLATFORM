"""SUPERADMIN LAN state API coordinated with a fixed-function host controller."""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from psycopg2.extras import RealDictCursor, Json

from auth import require_superadmin_user
from platform_roles import _connection


router = APIRouter(
    prefix="/admin/superadmin/lan",
    tags=["lan-superadmin"],
    dependencies=[Depends(require_superadmin_user)],
)


class LanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


@contextmanager
def _transaction():
    with closing(_connection()) as connection:
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                yield cursor
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def _serialize(row):
    result = dict(row)
    heartbeat = result.get("controller_last_seen_at")
    controller_available = bool(
        heartbeat
        and heartbeat >= datetime.now(timezone.utc) - timedelta(seconds=20)
    )
    for key in ("requested_at", "applied_at", "updated_at", "controller_last_seen_at"):
        if result.get(key):
            result[key] = result[key].isoformat()
    if result.get("lan_subnet") is not None:
        result["lan_subnet"] = str(result["lan_subnet"])
    result["controller_available"] = controller_available
    result["host_action_required"] = (
        result["requested_enabled"] != result["effective_enabled"]
        or bool(result.get("last_error"))
        or not controller_available
    )
    if result.get("last_error") or not controller_available:
        result["display_status"] = "error"
    elif result["requested_enabled"] != result["effective_enabled"]:
        result["display_status"] = "enabling" if result["requested_enabled"] else "disabling"
    else:
        result["display_status"] = "enabled" if result["effective_enabled"] else "disabled"
    return result


def get_state():
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT * FROM ctc_admin.lan_access WHERE id = 1")
            row = cursor.fetchone()
    if not row:
        raise RuntimeError("LAN state row is missing")
    return _serialize(row)


def request_state(enabled, user):
    with _transaction() as cursor:
        cursor.execute("SELECT * FROM ctc_admin.lan_access WHERE id = 1 FOR UPDATE")
        previous = dict(cursor.fetchone())
        cursor.execute(
            """
            UPDATE ctc_admin.lan_access
               SET requested_enabled = %s,
                   requested_by_user_id = %s,
                   requested_by_email = %s,
                   requested_at = now(),
                   last_error = NULL,
                   apply_status = 'idle',
                   applying_version = NULL,
                   version = version + 1,
                   updated_at = now()
             WHERE id = 1
             RETURNING *
            """,
            (enabled, user["id"], user.get("email")),
        )
        current = dict(cursor.fetchone())
        cursor.execute(
            """
            INSERT INTO ctc_admin.lan_audit_log
                (actor_id, actor_email, action, previous_value, new_value)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                user["id"],
                user.get("email"),
                "enable_requested" if enabled else "disable_requested",
                Json({"requested_enabled": previous["requested_enabled"]}),
                Json({"requested_enabled": enabled}),
            ),
        )
    return _serialize(current)


@router.get("")
def read_lan_state():
    try:
        return get_state()
    except Exception as error:
        raise HTTPException(status_code=503, detail="LAN state store unavailable") from error


@router.put("")
def change_lan_state(body: LanRequest, request: Request):
    try:
        return request_state(body.enabled, request.state.openwebui_user)
    except Exception as error:
        raise HTTPException(status_code=503, detail="Unable to record LAN access request") from error
