"""Migration 0004 on a database that already holds legacy data (never destructive)."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from study_support import apply_migrations


@pytest.fixture
def old_db(pg_server):
    """A database at revision 0003 containing legacy quiz/flashcard data."""
    name = pg_server.new_database(
        migrations=["0001_initial_schema", "0002_legacy_tables", "0003_single_owner_platform"], from_template=False
    )
    url = pg_server.sync_url(name)
    engine = create_engine(url)
    with engine.begin() as c:
        for vid in (3, 4):
            c.execute(text(
                "INSERT INTO videos (id, filename, title, status, is_published, created_at, updated_at) "
                "VALUES (:i, 'f.mp4', 't', 'ready', false, now(), now())"), {"i": vid})
        # legacy day-based quizzes (video_id NULL) and cards
        c.execute(text("INSERT INTO quizzes (day, title) VALUES (1, 'Day 1'), (3, 'Day 3')"))
        c.execute(text("INSERT INTO quiz_questions (quiz_id, question, option_a, option_b, option_c, option_d, answer) "
                       "SELECT id, 'q', 'a', 'b', 'c', 'd', 'A' FROM quizzes"))
        c.execute(text(
            "INSERT INTO flashcards (video_id, chunk_source, front, back, type, difficulty) VALUES "
            "(NULL, 'chunks/Day-01/04. Paragraph.json', 'legacy', 'x', 'concept', 'easy'),"
            "(NULL, 'chunks/video_3.json', 'orphan3', 'x', 'concept', 'easy'),"
            "(NULL, 'chunks/video_30.json', 'orphan-no-video-30', 'x', 'concept', 'easy'),"
            "(4, 'chunks/video_4.json', 'already-linked', 'x', 'concept', 'easy')"))
        c.execute(text("INSERT INTO flashcard_progress (card_id) SELECT id FROM flashcards"))
    yield url, engine
    engine.dispose()


def _rows(engine, sql: str):
    with engine.connect() as c:
        return [tuple(r) for r in c.execute(text(sql)).fetchall()]


def test_upgrade_adds_columns_index_and_backfills_only_exact_matches(old_db):
    url, engine = old_db
    quizzes_before = _rows(engine, "SELECT id, day, title FROM quizzes ORDER BY id")
    questions_before = _rows(engine, "SELECT count(*) FROM quiz_questions")

    apply_migrations(url, ["0004_video_study_materials"])

    cols = {r[0] for r in _rows(engine, "SELECT column_name FROM information_schema.columns WHERE table_name = 'videos'")}
    assert {"quiz_status", "flashcards_status", "study_materials_error"} <= cols
    assert _rows(engine, "SELECT indexname FROM pg_indexes WHERE indexname = 'uq_quizzes_video_id'") == [("uq_quizzes_video_id",)]

    # nothing legacy was lost or altered
    assert _rows(engine, "SELECT id, day, title FROM quizzes ORDER BY id") == quizzes_before
    assert _rows(engine, "SELECT count(*) FROM quiz_questions") == questions_before
    assert _rows(engine, "SELECT count(*) FROM flashcards") == [(4,)]
    assert _rows(engine, "SELECT count(*) FROM flashcard_progress") == [(4,)]

    linked = dict(_rows(engine, "SELECT front, video_id FROM flashcards"))
    assert linked == {
        "legacy": None,                  # day-folder card untouched
        "orphan3": 3,                    # exact chunks/video_3.json -> linked to existing video 3
        "orphan-no-video-30": None,      # video 30 does not exist -> left alone (no FK error)
        "already-linked": 4,
    }


def test_upgrade_is_idempotent(old_db):
    url, engine = old_db
    apply_migrations(url, ["0004_video_study_materials"])
    apply_migrations(url, ["0004_video_study_materials"])  # second run must be a no-op
    assert _rows(engine, "SELECT count(*) FROM flashcards") == [(4,)]


def test_duplicate_video_ids_skip_the_unique_index_without_deleting_anything(old_db, capsys):
    url, engine = old_db
    with engine.begin() as c:
        c.execute(text("INSERT INTO quizzes (day, title, video_id) VALUES (-3, 'a', 3), (-30, 'b', 3)"))
    apply_migrations(url, ["0004_video_study_materials"])
    assert "duplicate quizzes.video_id" in capsys.readouterr().out
    assert _rows(engine, "SELECT indexname FROM pg_indexes WHERE indexname = 'uq_quizzes_video_id'") == []
    assert _rows(engine, "SELECT count(*) FROM quizzes WHERE video_id = 3") == [(2,)]


def test_downgrade_removes_only_what_0004_added(old_db):
    url, engine = old_db
    apply_migrations(url, ["0004_video_study_materials"])
    apply_migrations(url, ["0004_video_study_materials"], direction="downgrade")

    cols = {r[0] for r in _rows(engine, "SELECT column_name FROM information_schema.columns WHERE table_name = 'videos'")}
    assert not ({"quiz_status", "flashcards_status", "study_materials_error"} & cols)
    assert _rows(engine, "SELECT indexname FROM pg_indexes WHERE indexname = 'uq_quizzes_video_id'") == []
    assert _rows(engine, "SELECT count(*) FROM quizzes") == [(2,)]
    assert _rows(engine, "SELECT count(*) FROM flashcards") == [(4,)]
