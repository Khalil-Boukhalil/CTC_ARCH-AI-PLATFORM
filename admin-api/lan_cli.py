"""Fixed-function bridge used only by the trusted host deployment helper."""

import argparse
import json
from contextlib import closing
from ipaddress import IPv4Address, IPv4Network

from psycopg2.extras import Json, RealDictCursor

from platform_roles import _connection


def current_request():
    with closing(_connection()) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """SELECT requested_enabled, effective_enabled, version, apply_status,
                          applying_version, controller_host_ip, controller_subnet, last_error
                     FROM ctc_admin.lan_access WHERE id = 1"""
            )
            row = cursor.fetchone()
    if not row:
        raise RuntimeError("LAN state row is missing")
    value = dict(row)
    for key in ("controller_host_ip", "controller_subnet"):
        if value.get(key) is not None:
            value[key] = str(value[key])
    print(json.dumps(value))


def heartbeat(controller_id, version, subnet, host_ip):
    subnet = str(IPv4Network(subnet, strict=True))
    host_ip = str(IPv4Address(host_ip))
    if IPv4Address(host_ip) not in IPv4Network(subnet):
        raise ValueError("Controller host IP is outside the configured subnet")
    if not controller_id.startswith("host:") or len(controller_id) > 200:
        raise ValueError("Invalid controller identity")
    if not version or len(version) > 32:
        raise ValueError("Invalid controller version")
    with closing(_connection()) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE ctc_admin.lan_access
                      SET controller_id=%s, controller_version=%s,
                          controller_subnet=%s, controller_host_ip=%s,
                          controller_last_seen_at=now(), updated_at=now()
                    WHERE id=1""",
                (controller_id, version, subnet, host_ip),
            )
        connection.commit()


def begin_apply(request_version, actor):
    if not actor.startswith("host:") or len(actor) > 200:
        raise ValueError("Invalid controller identity")
    with closing(_connection()) as connection:
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT * FROM ctc_admin.lan_access WHERE id=1 FOR UPDATE")
                row = dict(cursor.fetchone())
                claimed = row["version"] == request_version
                if claimed:
                    cursor.execute(
                        """UPDATE ctc_admin.lan_access
                              SET apply_status='applying', applying_version=%s,
                                  controller_id=%s, controller_last_seen_at=now(),
                                  last_error=NULL, updated_at=now()
                            WHERE id=1""",
                        (request_version, actor),
                    )
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    print(json.dumps({"claimed": claimed, "version": row["version"]}))


def record_result(enabled, actor, subnet=None, error=None, request_version=None, host_ip=None):
    if subnet:
        subnet = str(IPv4Network(subnet, strict=True))
    if enabled and not subnet and not error:
        raise ValueError("A canonical IPv4 LAN subnet is required when enabling access")
    if not actor.startswith("host:") or len(actor) > 200:
        raise ValueError("Invalid controller identity")
    if host_ip:
        host_ip = str(IPv4Address(host_ip))
    if error:
        error = error[:500]

    with closing(_connection()) as connection:
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT * FROM ctc_admin.lan_access WHERE id = 1 FOR UPDATE")
                previous = dict(cursor.fetchone())
                version_matches = request_version is None or previous["version"] == request_version
                if error:
                    cursor.execute(
                        """UPDATE ctc_admin.lan_access
                              SET effective_enabled = false, lan_subnet = NULL,
                                  applied_by = %s, applied_at = now(),
                                  last_error = %s, apply_status = %s,
                                  applying_version = NULL,
                                  controller_host_ip = %s,
                                  controller_subnet = %s,
                                  controller_last_seen_at=now(), updated_at = now()
                            WHERE id = 1 RETURNING *""",
                        (actor, error, "error" if version_matches else "idle", host_ip, subnet),
                    )
                    action = "apply_failed"
                else:
                    cursor.execute(
                        """UPDATE ctc_admin.lan_access
                              SET effective_enabled = %s, lan_subnet = %s,
                                  applied_by = %s, applied_at = now(),
                                  last_error = NULL, apply_status = 'idle',
                                  applying_version = NULL,
                                  controller_host_ip = COALESCE(%s, controller_host_ip),
                                  controller_last_seen_at=now(), updated_at = now()
                            WHERE id = 1 RETURNING *""",
                        (enabled, subnet if enabled else None, actor, host_ip),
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
    heartbeat_parser = subparsers.add_parser("heartbeat")
    heartbeat_parser.add_argument("--controller-id", required=True)
    heartbeat_parser.add_argument("--controller-version", required=True)
    heartbeat_parser.add_argument("--subnet", required=True)
    heartbeat_parser.add_argument("--host-ip", required=True)
    begin = subparsers.add_parser("begin-apply")
    begin.add_argument("--version", required=True, type=int)
    begin.add_argument("--actor", required=True)
    result = subparsers.add_parser("record-result")
    result.add_argument("--enabled", required=True, choices=("true", "false"))
    result.add_argument("--actor", required=True)
    result.add_argument("--subnet")
    result.add_argument("--error")
    result.add_argument("--version", type=int)
    result.add_argument("--host-ip")
    args = parser.parse_args()
    if args.command == "get-requested":
        current_request()
    elif args.command == "heartbeat":
        heartbeat(args.controller_id, args.controller_version, args.subnet, args.host_ip)
    elif args.command == "begin-apply":
        begin_apply(args.version, args.actor)
    else:
        record_result(
            args.enabled == "true", args.actor, args.subnet, args.error,
            args.version, args.host_ip,
        )


if __name__ == "__main__":
    main()
