"""Track the trusted Windows LAN controller heartbeat and apply lifecycle.

Revision ID: 0008_lan_controller
Revises: 0007_video_generation
"""
from alembic import op

revision = "0008_lan_controller"
down_revision = "0007_video_generation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE ctc_admin.lan_access
            ADD COLUMN apply_status varchar(16) NOT NULL DEFAULT 'idle'
                CHECK (apply_status IN ('idle', 'applying', 'error')),
            ADD COLUMN applying_version integer,
            ADD COLUMN controller_id text,
            ADD COLUMN controller_version varchar(32),
            ADD COLUMN controller_last_seen_at timestamptz,
            ADD COLUMN controller_subnet cidr,
            ADD COLUMN controller_host_ip inet;
    """)


def downgrade():
    op.execute("""
        ALTER TABLE ctc_admin.lan_access
            DROP COLUMN controller_host_ip,
            DROP COLUMN controller_subnet,
            DROP COLUMN controller_last_seen_at,
            DROP COLUMN controller_version,
            DROP COLUMN controller_id,
            DROP COLUMN applying_version,
            DROP COLUMN apply_status;
    """)
