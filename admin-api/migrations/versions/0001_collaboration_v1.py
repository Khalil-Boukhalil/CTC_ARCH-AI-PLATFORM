"""Create Collaboration V1 schema.

Revision ID: 0001_collaboration_v1
Revises:
"""
from alembic import op

revision = "0001_collaboration_v1"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE ctc_collab.projects (
            id uuid PRIMARY KEY,
            name varchar(160) NOT NULL,
            owner_user_id text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE ctc_collab.project_members (
            project_id uuid NOT NULL REFERENCES ctc_collab.projects(id) ON DELETE CASCADE,
            user_id text,
            email varchar(320) NOT NULL,
            display_name varchar(160),
            role varchar(16) NOT NULL CHECK (role IN ('owner', 'editor', 'viewer')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (project_id, email),
            UNIQUE (project_id, user_id)
        );
        CREATE INDEX project_members_user_id_idx ON ctc_collab.project_members(user_id);
        CREATE INDEX project_members_email_idx ON ctc_collab.project_members(lower(email));

        CREATE TABLE ctc_collab.chats (
            id uuid PRIMARY KEY,
            project_id uuid NOT NULL REFERENCES ctc_collab.projects(id) ON DELETE CASCADE,
            title varchar(200) NOT NULL,
            created_by_user_id text NOT NULL,
            next_sequence bigint NOT NULL DEFAULT 1 CHECK (next_sequence > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX chats_project_id_idx ON ctc_collab.chats(project_id, created_at);

        CREATE TABLE ctc_collab.messages (
            id uuid PRIMARY KEY,
            chat_id uuid NOT NULL REFERENCES ctc_collab.chats(id) ON DELETE CASCADE,
            sequence bigint NOT NULL CHECK (sequence > 0),
            role varchar(16) NOT NULL CHECK (role IN ('user', 'assistant')),
            sender_user_id text,
            sender_name varchar(160) NOT NULL,
            sender_email varchar(320),
            content text NOT NULL DEFAULT '',
            status varchar(16) NOT NULL DEFAULT 'completed' CHECK (status IN ('pending', 'streaming', 'completed', 'failed')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (chat_id, sequence)
        );
        CREATE INDEX messages_chat_sequence_idx ON ctc_collab.messages(chat_id, sequence);
    """)


def downgrade():
    op.execute("DROP SCHEMA IF EXISTS ctc_collab CASCADE")
