"""Add CTC platform SUPERADMIN entitlements.

Revision ID: 0005_superadmin
Revises: 0004_cost_budgets
"""
from alembic import op

revision = "0005_superadmin"
down_revision = "0004_cost_budgets"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE SCHEMA IF NOT EXISTS ctc_admin;
        CREATE TABLE ctc_admin.superadmins (
            openwebui_user_id text PRIMARY KEY,
            source varchar(32) NOT NULL CHECK (source IN ('environment-bootstrap')),
            created_at timestamptz NOT NULL DEFAULT now()
        );
    """)


def downgrade():
    op.execute("""
        DROP TABLE ctc_admin.superadmins;
        DROP SCHEMA ctc_admin;
    """)
