"""Add asynchronous video generation job metadata.

No generated video bytes or provider credentials are stored.

Revision ID: 0007_video_generation
Revises: 0006_lan_access
"""
from alembic import op

revision = "0007_video_generation"
down_revision = "0006_lan_access"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE SCHEMA ctc_video;
        CREATE TABLE ctc_video.jobs (
            id uuid PRIMARY KEY,
            provider_job_id text UNIQUE,
            provider_generation_id text,
            user_id text NOT NULL,
            user_email text,
            tier varchar(8) NOT NULL CHECK (tier IN ('LITE', 'FAST', 'MAX')),
            model_id text NOT NULL,
            prompt_sha256 char(64) NOT NULL,
            prompt_chars integer NOT NULL CHECK (prompt_chars BETWEEN 1 AND 2000),
            aspect_ratio varchar(16) NOT NULL,
            duration_seconds integer NOT NULL CHECK (duration_seconds BETWEEN 1 AND 60),
            resolution varchar(16) NOT NULL,
            generate_audio boolean NOT NULL DEFAULT true,
            status varchar(16) NOT NULL CHECK (status IN (
                'submitting', 'pending', 'in_progress', 'completed',
                'failed', 'cancelled', 'expired'
            )),
            output_count integer NOT NULL DEFAULT 0 CHECK (output_count >= 0),
            provider_cost_usd numeric(14,6),
            error_message text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz
        );
        CREATE INDEX video_jobs_user_created_idx
            ON ctc_video.jobs (user_id, created_at DESC);
        CREATE INDEX video_jobs_status_idx
            ON ctc_video.jobs (status, updated_at);
    """)


def downgrade():
    op.execute("DROP SCHEMA ctc_video CASCADE")
