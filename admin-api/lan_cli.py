"""Fixed-function bridge used only by the trusted host deployment helper."""

import argparse
import json
from contextlib import closing
from ipaddress import IPv4Network

from psycopg2.extras import Json, RealDictCursor

from platform_roles import _connection


def current_request():
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT requested_enabled, effective_enabled, version FROM ctc_admin.lan_access WHERE id = 1"
            )
            row = cursor.fetchone()
    if not row:
        raise RuntimeError("LAN state row is missing")
    print(json.dumps(dict(row)))


def record_result(enabled, actor, subnet=None, error=None):
    if subnet:
        subnet = str(IPv4Network(subnet, strict=True))
    if enabled and not subnet and not error:
        raise ValueError("A canonical IPv4 LAN subnet is required when enabling access")
    if len(actor) > 200:
        raise ValueError("Actor is too long")
    if error:
        error = error[:500]

    with closing(_connection()) as connection:
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT * FROM ctc_admin.lan_access WHERE id = 1 FOR UPDATE")
                previous = dict(cursor.fetchone())
                if error:
                    cursor.execute(
                        """UPDATE ctc_admin.lan_access
                              SET effective_enabled = false, lan_subnet = NULL,
                                  applied_by = %s, applied_at = now(),
                                  last_error = %s, updated_at = now()
                            WHERE id = 1 RETURNING *""",
                        (actor, error),
                    )
                    action = "apply_failed"
                else:
                    cursor.execute(
                        """UPDATE ctc_admin.lan_access
                              SET effective_enabled = %s, lan_subnet = %s,
                                  applied_by = %s, applied_at = now(),
                                  last_error = NULL, updated_at = now()
                            WHERE id = 1 RETURNING *""",
                        (enabled, subnet if enabled else None, actor),
                    )
                    action = "enable_applied" if enabled else "disable_applied"
                current = dict(cursor.fetchone())
                cursor.execute(
                    """INSERT INTO ctc_admin.lan_audit_log
                           (actor_id, action, previous_value, new_value)
                         VALUES (%s, %s, %s, %s)""",
                    (
                        actor,
                        action,
                        Json({"effective_enabled": previous["effective_enabled"], "lan_subnet": str(previous["lan_subnet"]) if previous["lan_subnet"] else None}),
                        Json({"effective_enabled": current["effective_enabled"], "lan_subnet": str(current["lan_subnet"]) if current["lan_subnet"] else None, "error": error}),
                    ),
                )
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("get-requested")
    result = subparsers.add_parser("record-result")
    result.add_argument("--enabled", required=True, choices=("true", "false"))
    result.add_argument("--actor", required=True)
    result.add_argument("--subnet")
    result.add_argument("--error")
    args = parser.parse_args()
    if args.command == "get-requested":
        current_request()
    else:
        record_result(args.enabled == "true", args.actor, args.subnet, args.error)


if __name__ == "__main__":
    main()
