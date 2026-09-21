# CTC ARCH SUPERADMIN

SUPERADMIN is a CTC-owned platform entitlement layered on a normal Open WebUI
administrator account. It does not create a second login, password, API key or
authentication bypass. Every request must first pass Open WebUI authentication
and must still report the native `admin` role; Admin API then checks the stable
Open WebUI user UUID in PostgreSQL.

## Initialize on a new host

1. Start the platform locally with `CTC_SUPERADMIN_USER_IDS` empty and create the
   intended Open WebUI administrator through the normal first-user process.
2. On the host, list the local account UUIDs (this does not print credentials):

   ```powershell
   docker exec open-webui python -c "import sqlite3; c=sqlite3.connect('/app/backend/data/webui.db'); [print(r[0], r[1], r[2]) for r in c.execute('select id,email,role from user order by created_at')]"
   ```

3. Put the intended administrator's exact UUID in the untracked `.env` file:

   ```text
   CTC_SUPERADMIN_USER_IDS=11111111-1111-4111-8111-111111111111
   ```

   Multiple recovery identities may be comma-separated. The value is an
   authorization identifier, not a credential, but `.env` remains protected
   because it contains the actual platform secrets.
4. Recreate Admin API: `docker compose up -d --no-deps --force-recreate admin-api`.
   Its normal Alembic startup creates the table, then bootstrap inserts only
   missing UUIDs. Repeating the command never creates duplicate users or grants.
5. Sign in as that same account and open `/admin/`. A normal admin remains
   `ADMIN`; the configured account reports `SUPERADMIN` from
   `GET /admin-api/admin/platform/access`.

## Recovery or migration

Database restores preserve the entitlement because the Open WebUI data volume
and PostgreSQL contain the same stable user UUID. For a fresh installation,
create the recovery administrator normally, obtain its new UUID with the command
above, append it to `CTC_SUPERADMIN_USER_IDS`, and recreate Admin API. Bootstrap
is additive: removing a UUID from the environment does not silently revoke an
existing emergency administrator. Direct database removal should be performed
only as a deliberate audited maintenance operation.

Never identify SUPERADMIN by email alone: Open WebUI administrators can edit
account emails, while authenticated user UUIDs are stable and are supplied by
Open WebUI itself rather than trusted from browser headers.
