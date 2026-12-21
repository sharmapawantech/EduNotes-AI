"""per-video study materials: status columns, quiz uniqueness, flashcard backfill

Additive and non-destructive — no existing row is deleted or rewritten
except the optional, idempotent ``flashcards.video_id`` backfill below.

* ``videos``: adds ``quiz_status``, ``flashcards_status`` and
  ``study_materials_error`` so the owner can see whether a video's quiz /
  flashcards were really generated and why not when they were not.
* ``quizzes``: a partial UNIQUE index on ``video_id`` (where not NULL) —
  a video can have at most one quiz, enforced by the database. Legacy
  day-based quizzes (``video_id IS NULL``) are not affected. If pre-existing
  duplicate ``video_id`` values are found the index is skipped (nothing is
  deleted) and a warning is printed.
* ``flashcards``: rows whose ``video_id`` is NULL but whose ``chunk_source``
  is exactly ``chunks/video_<id>.json`` (the per-video chunk file name
  EduNotes writes) are linked to that video, if that video exists. Legacy
  day-folder cards (``Day-01/...``) never match and are left alone.

``downgrade`` removes only what this revision added; it never touches quiz
or flashcard data.

Revision ID: 0004_video_study_materials
Revises: 0003_single_owner_platform
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_video_study_materials"
down_revision: Union[str, Sequence[str], None] = "0003_single_owner_platform"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "videos" in tables:
        cols = {c["name"] for c in inspector.get_columns("videos")}
        if "quiz_status" not in cols:
            op.add_column("videos", sa.Column("quiz_status", sa.String(length=16), nullable=True))
        if "flashcards_status" not in cols:
            op.add_column("videos", sa.Column("flashcards_status", sa.String(length=16), nullable=True))
        if "study_materials_error" not in cols:
            op.add_column("videos", sa.Column("study_materials_error", sa.Text(), nullable=True))

    if "quizzes" in tables:
        qcols = {c["name"] for c in inspector.get_columns("quizzes")}
        if "video_id" in qcols:
            duplicates = bind.execute(
                sa.text(
                    "SELECT video_id FROM quizzes WHERE video_id IS NOT NULL "
                    "GROUP BY video_id HAVING COUNT(*) > 1"
                )
            ).fetchall()
            if duplicates:
                print(
                    "WARNING: duplicate quizzes.video_id values "
                    f"{[r[0] for r in duplicates]}; skipping uq_quizzes_video_id. "
                    "Resolve the duplicates, then create the index manually."
                )
            else:
                op.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_quizzes_video_id "
                    "ON quizzes (video_id) WHERE video_id IS NOT NULL"
                )

    if "flashcards" in tables and "videos" in tables:
        op.execute(
            """
            UPDATE flashcards AS f
            SET video_id = v.id
            FROM videos AS v
            WHERE f.video_id IS NULL
              AND f.chunk_source = 'chunks/video_' || v.id::text || '.json'
            """
        )


def downgrade() -> None:
    """Remove only what this revision added; never touch quiz/flashcard data."""
    op.execute("DROP INDEX IF EXISTS uq_quizzes_video_id")
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "videos" in set(inspector.get_table_names()):
        cols = {c["name"] for c in inspector.get_columns("videos")}
        for name in ("study_materials_error", "flashcards_status", "quiz_status"):
            if name in cols:
                op.drop_column("videos", name)
