"""Add Collaboration V3 employee experience and project controls.

Revision ID: 0003_collaboration_v3
Revises: 0002_collaboration_v2
"""
from alembic import op

revision = "0003_collaboration_v3"
down_revision = "0002_collaboration_v2"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE ctc_collab.projects ADD COLUMN version integer NOT NULL DEFAULT 1;
        ALTER TABLE ctc_collab.projects ADD COLUMN archived_at timestamptz;
        ALTER TABLE ctc_collab.project_members ADD COLUMN version integer NOT NULL DEFAULT 1;

        CREATE TABLE ctc_collab.notifications (
            id uuid PRIMARY KEY,
            recipient_user_id text,
            recipient_email varchar(320) NOT NULL,
            kind varchar(32) NOT NULL,
            title varchar(240) NOT NULL,
            project_id uuid REFERENCES ctc_collab.projects(id) ON DELETE CASCADE,
            chat_id uuid REFERENCES ctc_collab.chats(id) ON DELETE CASCADE,
            message_id uuid REFERENCES ctc_collab.messages(id) ON DELETE CASCADE,
            actor_user_id text NOT NULL,
            actor_name varchar(160) NOT NULL,
            read_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX notifications_recipient_idx ON ctc_collab.notifications(recipient_user_id, recipient_email, created_at DESC);

        CREATE TABLE ctc_collab.message_mentions (
            message_id uuid NOT NULL REFERENCES ctc_collab.messages(id) ON DELETE CASCADE,
            mentioned_user_id text,
            mentioned_email varchar(320) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(message_id, mentioned_email)
        );

        CREATE TABLE ctc_collab.chat_reads (
            chat_id uuid NOT NULL REFERENCES ctc_collab.chats(id) ON DELETE CASCADE,
            user_id text NOT NULL,
            last_read_sequence bigint NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(chat_id, user_id)
        );

        CREATE TABLE ctc_collab.message_reactions (
            message_id uuid NOT NULL REFERENCES ctc_collab.messages(id) ON DELETE CASCADE,
            user_id text NOT NULL,
            user_name varchar(160) NOT NULL,
            emoji varchar(16) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(message_id, user_id, emoji)
        );

        CREATE TABLE ctc_collab.project_files (
            id uuid PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES ctc_collab.projects(id) ON DELETE CASCADE,
            storage_name varchar(80) NOT NULL UNIQUE,
            original_name varchar(255) NOT NULL,
            content_type varchar(160) NOT NULL,
            size_bytes bigint NOT NULL CHECK(size_bytes BETWEEN 0 AND 26214400),
            version integer NOT NULL DEFAULT 1,
            uploaded_by_user_id text NOT NULL,
            uploaded_by_name varchar(160) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX project_files_project_idx ON ctc_collab.project_files(project_id, created_at DESC);
    """)


def downgrade():
    op.execute("""
        DROP TABLE ctc_collab.project_files;
        DROP TABLE ctc_collab.message_reactions;
        DROP TABLE ctc_collab.chat_reads;
        DROP TABLE ctc_collab.message_mentions;
        DROP TABLE ctc_collab.notifications;
        ALTER TABLE ctc_collab.project_members DROP COLUMN version;
        ALTER TABLE ctc_collab.projects DROP COLUMN archived_at;
        ALTER TABLE ctc_collab.projects DROP COLUMN version;
    """)
