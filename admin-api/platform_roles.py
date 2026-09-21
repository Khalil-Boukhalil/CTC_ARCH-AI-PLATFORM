"""CTC-owned platform entitlements layered on Open WebUI authentication.

Open WebUI currently owns credentials and exposes the roles ``admin``, ``user``
and ``pending``.  SUPERADMIN is deliberately kept as a separate entitlement:
the account must still authenticate successfully and still be an Open WebUI
administrator before this module is consulted.
"""

import os
from contextlib import closing
from uuid import UUID

import psycopg2


SUPERADMIN_ENV = "CTC_SUPERADMIN_USER_IDS"


def configured_superadmin_ids(value=None):
    """Return canonical, de-duplicated UUIDs from the bootstrap setting."""
    raw = os.getenv(SUPERADMIN_ENV, "") if value is None else value
    result = []
    seen = set()
    for item in raw.split(","):
        candidate = item.strip()
        if not candidate:
            continue
        try:
            canonical = str(UUID(candidate))
        except ValueError as error:
            raise ValueError(
                f"{SUPERADMIN_ENV} contains an invalid Open WebUI user UUID"
            ) from error
        if canonical not in seen:
            seen.add(canonical)
            result.append(canonical)
    return result


def _connection():
    required = (
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    )
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise ValueError(f"Missing configuration: {', '.join(missing)}")
    return psycopg2.connect(
        host=os.environ["POSTGRES_HOST"],
        port=os.environ["POSTGRES_PORT"],
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    )


def bootstrap_superadmins(value=None, connection_factory=_connection):
    """Add configured identities without deleting or duplicating existing ones."""
    user_ids = configured_superadmin_ids(value)
    if not user_ids:
        return {"configured": 0, "inserted": 0}

    with closing(connection_factory()) as connection:
        try:
            with connection.cursor() as cursor:
                inserted = 0
                for user_id in user_ids:
                    cursor.execute(
                        """
                        INSERT INTO ctc_admin.superadmins (openwebui_user_id, source)
                        VALUES (%s, 'environment-bootstrap')
                        ON CONFLICT (openwebui_user_id) DO NOTHING
                        """,
                        (user_id,),
                    )
                    inserted += cursor.rowcount
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    return {"configured": len(user_ids), "inserted": inserted}


def is_superadmin(user_id, connection_factory=_connection):
    if not user_id:
        return False
    with closing(connection_factory()) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM ctc_admin.superadmins
                    WHERE openwebui_user_id = %s
                )
                """,
                (str(user_id),),
            )
            row = cursor.fetchone()
    return bool(row and row[0])
