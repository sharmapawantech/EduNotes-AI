"""create the tables the legacy_ai modules read and write

The quiz, flashcard, review and YouTube gateways wrap ``legacy_ai``
modules that use their own tables, which are intentionally *not* part of
the ORM metadata. They were previously created only when a legacy CLI
script happened to run, so on a fresh database endpoints such as
``/flashcards/due`` and ``/quizzes/statistics`` failed with
``relation "flashcards" does not exist``.

Every statement is ``IF NOT EXISTS`` and copied verbatim from the legacy
modules, so this is a no-op on a database that already has them.
``downgrade`` deliberately drops nothing: these tables hold user data.

Revision ID: 0002_legacy_tables
Revises: 0001_initial
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002_legacy_tables"
down_revision: Union[str, Sequence[str], None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STATEMENTS = (
    # legacy_ai/quiz_generator.py
    """
    CREATE TABLE IF NOT EXISTS quizzes (
        id         SERIAL PRIMARY KEY,
        day        INTEGER NOT NULL UNIQUE,
        title      TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS quiz_questions (
        id          SERIAL PRIMARY KEY,
        quiz_id     INTEGER REFERENCES quizzes(id) ON DELETE CASCADE,
        question    TEXT NOT NULL,
        option_a    TEXT NOT NULL,
        option_b    TEXT NOT NULL,
        option_c    TEXT NOT NULL,
        option_d    TEXT NOT NULL,
        answer      TEXT NOT NULL CHECK (answer IN ('A','B','C','D')),
        explanation TEXT,
        difficulty  TEXT CHECK (difficulty IN ('easy','medium','hard')),
        created_at  TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS quiz_attempts (
        id           SERIAL PRIMARY KEY,
        quiz_id      INTEGER REFERENCES quizzes(id) ON DELETE CASCADE,
        student_name TEXT NOT NULL,
        roll_number  TEXT NOT NULL,
        score        INTEGER NOT NULL,
        total        INTEGER NOT NULL,
        passed       BOOLEAN NOT NULL,
        answers      JSONB,
        attempted_at TIMESTAMP DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_quiz_day ON quizzes (day)",
    "CREATE INDEX IF NOT EXISTS idx_attempts_quiz ON quiz_attempts (quiz_id)",
    "CREATE INDEX IF NOT EXISTS idx_attempts_student ON quiz_attempts (student_name, roll_number)",
    # legacy_ai/flashcard_generator.py
    """
    CREATE TABLE IF NOT EXISTS flashcards (
        id           SERIAL PRIMARY KEY,
        video_id     INTEGER REFERENCES videos(id) ON DELETE CASCADE,
        chunk_source TEXT NOT NULL,
        front        TEXT NOT NULL,
        back         TEXT NOT NULL,
        type         TEXT NOT NULL CHECK (type IN ('concept', 'code')),
        difficulty   TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard')),
        created_at   TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS flashcard_progress (
        id          SERIAL PRIMARY KEY,
        card_id     INTEGER REFERENCES flashcards(id) ON DELETE CASCADE,
        status      TEXT DEFAULT 'new' CHECK (status IN ('new', 'learning', 'mastered')),
        ease        TEXT DEFAULT 'again' CHECK (ease IN ('again', 'hard', 'easy')),
        next_review TIMESTAMP DEFAULT NOW(),
        reviewed_at TIMESTAMP DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_fc_chunk ON flashcards (chunk_source)",
    "CREATE INDEX IF NOT EXISTS idx_fc_video ON flashcards (video_id)",
    "CREATE INDEX IF NOT EXISTS idx_fp_review ON flashcard_progress (next_review)",
    # legacy_ai/youtube_ingest.py
    """
    CREATE TABLE IF NOT EXISTS yt_playlists (
        id             SERIAL PRIMARY KEY,
        playlist_url   TEXT NOT NULL UNIQUE,
        playlist_title TEXT,
        channel_name   TEXT,
        created_at     TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS yt_videos (
        id             SERIAL PRIMARY KEY,
        youtube_url    TEXT NOT NULL UNIQUE,
        title          TEXT NOT NULL,
        channel_name   TEXT,
        language       TEXT,
        chunk_source   TEXT NOT NULL,
        playlist_id    INTEGER REFERENCES yt_playlists(id) ON DELETE SET NULL,
        created_at     TIMESTAMP DEFAULT NOW()
    )
    """,
)


def upgrade() -> None:
    """Create the legacy tables if they do not already exist."""
    for statement in _STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Intentionally a no-op: never drop tables that hold user data."""
