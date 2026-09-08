"""Add Collaboration V2 audit and durable AI jobs.

Revision ID: 0002_collaboration_v2
Revises: 0001_collaboration_v1
"""
from alembic import op

revision = "0002_collaboration_v2"
down_revision = "0001_collaboration_v1"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE ctc_collab.audit_events (
            id bigserial PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES ctc_collab.projects(id) ON DELETE CASCADE,
            chat_id uuid REFERENCES ctc_collab.chats(id) ON DELETE SET NULL,
            message_id uuid REFERENCES ctc_collab.messages(id) ON DELETE SET NULL,
            actor_user_id text NOT NULL,
            actor_name varchar(160) NOT NULL,
            actor_email varchar(320) NOT NULL,
            action varchar(64) NOT NULL,
            target_type varchar(32),
            target_id text,
            details jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX audit_project_created_idx
            ON ctc_collab.audit_events(project_id, created_at DESC, id DESC);

        CREATE TABLE ctc_collab.ai_jobs (
            id uuid PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES ctc_collab.projects(id) ON DELETE CASCADE,
            chat_id uuid NOT NULL REFERENCES ctc_collab.chats(id) ON DELETE CASCADE,
            user_message_id uuid NOT NULL REFERENCES ctc_collab.messages(id) ON DELETE CASCADE,
            assistant_message_id uuid NOT NULL UNIQUE REFERENCES ctc_collab.messages(id) ON DELETE CASCADE,
            requested_by_user_id text NOT NULL,
            requested_by_name varchar(160) NOT NULL,
            requested_by_email varchar(320) NOT NULL,
            status varchar(16) NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            max_attempts integer NOT NULL DEFAULT 2 CHECK (max_attempts BETWEEN 1 AND 5),
            cancel_requested boolean NOT NULL DEFAULT false,
            last_error text,
            locked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz
        );
        CREATE INDEX ai_jobs_claim_idx ON ctc_collab.ai_jobs(status, created_at);

        ALTER TABLE ctc_collab.messages DROP CONSTRAINT messages_status_check;
        ALTER TABLE ctc_collab.messages ADD CONSTRAINT messages_status_check
            CHECK (status IN ('pending', 'streaming', 'completed', 'failed', 'cancelled'));
    """)


def downgrade():
    op.execute("""
        ALTER TABLE ctc_collab.messages DROP CONSTRAINT messages_status_check;
        ALTER TABLE ctc_collab.messages ADD CONSTRAINT messages_status_check
            CHECK (status IN ('pending', 'streaming', 'completed', 'failed'));
        DROP TABLE ctc_collab.ai_jobs;
        DROP TABLE ctc_collab.audit_events;
    """)
