"""single-owner platform: folders, publishing, summaries, chat conversations

Additive migration that preserves all existing tables and legacy data:
- Creates ``folders``, ``chat_conversations``, and ``chat_messages``.
- Adds ``folder_id``, ``description``, ``is_published``, ``published_at``,
  ``duration_seconds``, ``summary``, and ``chapters_json`` to ``videos``.
- Adds optional ``video_id`` to legacy ``quizzes`` and ``session_hash`` to
  legacy ``quiz_attempts`` when those tables exist.

Revision ID: 0003_single_owner_platform
Revises: 0002_legacy_tables
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_single_owner_platform"
down_revision: Union[str, Sequence[str], None] = "0002_legacy_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "folders" not in existing_tables:
        op.create_table(
            "folders",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("parent_id", sa.Integer(), nullable=True),
            sa.Column("owner_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["owner_id"], ["users.id"], name=op.f("fk_folders_owner_id_users"), ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["parent_id"], ["folders.id"], name=op.f("fk_folders_parent_id_folders"), ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_folders")),
        )
        op.create_index(op.f("ix_folders_name"), "folders", ["name"], unique=False)
        op.create_index(op.f("ix_folders_owner_id"), "folders", ["owner_id"], unique=False)
        op.create_index(op.f("ix_folders_parent_id"), "folders", ["parent_id"], unique=False)

    if "videos" in existing_tables:
        video_cols = {col["name"] for col in inspector.get_columns("videos")}
        if "folder_id" not in video_cols:
            op.add_column("videos", sa.Column("folder_id", sa.Integer(), nullable=True))
            op.create_foreign_key(
                op.f("fk_videos_folder_id_folders"),
                "videos",
                "folders",
                ["folder_id"],
                ["id"],
                ondelete="SET NULL",
            )
            op.create_index(op.f("ix_videos_folder_id"), "videos", ["folder_id"], unique=False)
        if "description" not in video_cols:
            op.add_column("videos", sa.Column("description", sa.Text(), nullable=True))
        if "is_published" not in video_cols:
            op.add_column(
                "videos",
                sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            )
            op.create_index(op.f("ix_videos_is_published"), "videos", ["is_published"], unique=False)
        if "published_at" not in video_cols:
            op.add_column("videos", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
        if "duration_seconds" not in video_cols:
            op.add_column("videos", sa.Column("duration_seconds", sa.Float(), nullable=True))
        if "summary" not in video_cols:
            op.add_column("videos", sa.Column("summary", sa.Text(), nullable=True))
        if "chapters_json" not in video_cols:
            op.add_column("videos", sa.Column("chapters_json", sa.Text(), nullable=True))

    if "chat_conversations" not in existing_tables:
        op.create_table(
            "chat_conversations",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("video_id", sa.Integer(), nullable=True),
            sa.Column("owner_user_id", sa.Integer(), nullable=True),
            sa.Column("visitor_session_hash", sa.String(length=64), nullable=True),
            sa.Column("title", sa.String(length=255), nullable=False, server_default="New conversation"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["owner_user_id"],
                ["users.id"],
                name=op.f("fk_chat_conversations_owner_user_id_users"),
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["video_id"],
                ["videos.id"],
                name=op.f("fk_chat_conversations_video_id_videos"),
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_conversations")),
        )
        op.create_index(
            op.f("ix_chat_conversations_owner_user_id"), "chat_conversations", ["owner_user_id"], unique=False
        )
        op.create_index(op.f("ix_chat_conversations_video_id"), "chat_conversations", ["video_id"], unique=False)
        op.create_index(
            op.f("ix_chat_conversations_visitor_session_hash"),
            "chat_conversations",
            ["visitor_session_hash"],
            unique=False,
        )

    if "chat_messages" not in existing_tables:
        op.create_table(
            "chat_messages",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=16), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("citations_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["conversation_id"],
                ["chat_conversations.id"],
                name=op.f("fk_chat_messages_conversation_id_chat_conversations"),
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
        )
        op.create_index(
            op.f("ix_chat_messages_conversation_id"), "chat_messages", ["conversation_id"], unique=False
        )

    # Additive nullable columns on legacy tables (preserved for existing data)
    if "quizzes" in existing_tables:
        op.execute(
            "ALTER TABLE quizzes ADD COLUMN IF NOT EXISTS video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL"
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_quizzes_video_id ON quizzes (video_id)")
    if "quiz_attempts" in existing_tables:
        op.execute("ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS session_hash TEXT")
        op.execute("CREATE INDEX IF NOT EXISTS idx_quiz_attempts_session ON quiz_attempts (session_hash)")


def downgrade() -> None:
    """Deliberately non-destructive for user data."""
    pass
