"""Add requested/effective LAN exposure state and audit history.

Revision ID: 0006_lan_access
Revises: 0005_superadmin
"""
from alembic import op

revision = "0006_lan_access"
down_revision = "0005_superadmin"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE ctc_admin.lan_access (
            id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            requested_enabled boolean NOT NULL DEFAULT false,
            effective_enabled boolean NOT NULL DEFAULT false,
            lan_subnet cidr,
            version integer NOT NULL DEFAULT 1,
            requested_by_user_id text,
            requested_by_email text,
            requested_at timestamptz,
            applied_by text,
            applied_at timestamptz,
            last_error text,
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        INSERT INTO ctc_admin.lan_access (id) VALUES (1) ON CONFLICT DO NOTHING;

        CREATE TABLE ctc_admin.lan_audit_log (
            id bigserial PRIMARY KEY,
            actor_id text NOT NULL,
            actor_email text,
            action varchar(40) NOT NULL CHECK (action IN (
                'enable_requested', 'disable_requested',
                'enable_applied', 'disable_applied', 'apply_failed'
            )),
            previous_value jsonb,
            new_value jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX lan_audit_created_idx
            ON ctc_admin.lan_audit_log (created_at DESC, id DESC);
    """)


def downgrade():
    op.execute("""
        DROP TABLE ctc_admin.lan_audit_log;
        DROP TABLE ctc_admin.lan_access;
    """)
