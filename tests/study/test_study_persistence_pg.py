"""Legacy persistence helpers against a real PostgreSQL schema (migrations 0001-0004)."""

from __future__ import annotations

import psycopg2
import pytest

from study_support import make_cards_payload, make_quiz_payload


# ================================================================== quizzes
def test_video_quiz_is_linked_to_the_video(legacy, conn, db):
    db.add_video(5)
    quiz_id, created = legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload(n=4), "Video 5 Quiz")
    assert created
    assert db.all("SELECT video_id, day FROM quizzes WHERE id = :i", i=quiz_id) == [(5, -5)]
    assert db.one("SELECT count(*) FROM quiz_questions WHERE quiz_id = :i", i=quiz_id) == 4


def test_repeated_generation_does_not_duplicate_the_quiz(legacy, conn, db):
    db.add_video(5)
    first, created1 = legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("A"))
    second, created2 = legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("B"))
    assert created1 and not created2
    assert first == second
    assert db.one("SELECT count(*) FROM quizzes WHERE video_id = 5") == 1
    # the original questions were kept (not silently overwritten)
    assert db.one("SELECT question FROM quiz_questions WHERE quiz_id = :i ORDER BY id LIMIT 1", i=first).startswith("A ")


def test_replace_swaps_questions_in_one_quiz_row(legacy, conn, db):
    db.add_video(5)
    legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("OLD", n=3))
    new_id, created = legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("NEW", n=2), replace=True)
    assert created
    assert db.one("SELECT count(*) FROM quizzes WHERE video_id = 5") == 1
    questions = db.all("SELECT question FROM quiz_questions WHERE quiz_id = :i", i=new_id)
    assert len(questions) == 2 and all(q[0].startswith("NEW") for q in questions)


def test_failed_replace_keeps_the_previous_quiz(legacy, conn, db):
    db.add_video(5)
    old_id, _ = legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("OLD", n=3))
    broken = make_quiz_payload("NEW", n=3)
    del broken[2]["option_d"]  # KeyError half-way through the inserts
    with pytest.raises(KeyError):
        legacy.quiz.save_video_quiz(conn, 5, broken, replace=True)
    assert db.all("SELECT id FROM quizzes WHERE video_id = 5") == [(old_id,)]
    assert db.one("SELECT count(*) FROM quiz_questions WHERE quiz_id = :i", i=old_id) == 3


def test_legacy_day_quiz_is_never_touched_by_video_quiz_operations(legacy, conn, db):
    """Video 5 and legacy Day 5 must not collide (the old day = video_id scheme did)."""
    db.add_video(5)
    legacy_id = legacy.quiz.save_quiz(conn, 5, make_quiz_payload("LEGACY", n=2))  # legacy day-based save
    assert db.all("SELECT day, video_id FROM quizzes WHERE id = :i", i=legacy_id) == [(5, None)]

    legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("VIDEO", n=3))
    legacy.quiz.save_video_quiz(conn, 5, make_quiz_payload("VIDEO2", n=3), replace=True)

    assert db.one("SELECT count(*) FROM quizzes") == 2
    assert db.one("SELECT count(*) FROM quiz_questions WHERE quiz_id = :i", i=legacy_id) == 2
    assert legacy.quiz.get_video_quiz_id(conn, 5) != legacy_id
    # the legacy day-based helpers still find only the legacy quiz
    assert legacy.quiz.quiz_exists(conn, 5)
    legacy.quiz.delete_quiz(conn, 5)  # legacy delete-by-day
    assert db.one("SELECT count(*) FROM quizzes WHERE video_id = 5") == 1, "video quiz must survive a day delete"


def test_database_refuses_two_quizzes_for_one_video(db):
    db.add_video(8)
    db.execute("INSERT INTO quizzes (day, title, video_id) VALUES (-8, 't', 8)")
    with pytest.raises(Exception, match="uq_quizzes_video_id|duplicate key"):
        db.execute("INSERT INTO quizzes (day, title, video_id) VALUES (-80, 't2', 8)")


def test_fetch_video_quiz_only_returns_that_videos_quiz(legacy, conn, db):
    db.add_video(1)
    db.add_video(2)
    legacy.quiz.save_video_quiz(conn, 1, make_quiz_payload("ONE"))
    legacy.quiz.save_video_quiz(conn, 2, make_quiz_payload("TWO"))
    assert all(q["question"].startswith("ONE") for q in legacy.quiz.fetch_video_quiz(conn, 1)["questions"])
    assert all(q["question"].startswith("TWO") for q in legacy.quiz.fetch_video_quiz(conn, 2)["questions"])
    assert legacy.quiz.fetch_video_quiz(conn, 3) is None


# ============================================================== flashcards
def _progress_count(db, video_id: int) -> int:
    return db.one(
        "SELECT count(*) FROM flashcard_progress p JOIN flashcards f ON f.id = p.card_id WHERE f.video_id = :v",
        v=video_id,
    )


def test_cards_are_stored_with_video_id_and_progress(legacy, conn, db):
    db.add_video(4)
    ids, created = legacy.cards.save_video_flashcards(conn, 4, make_cards_payload(n=3))
    assert created and len(ids) == 3
    rows = db.all("SELECT video_id, chunk_source FROM flashcards ORDER BY id")
    assert rows == [(4, "chunks/video_4.json")] * 3
    assert _progress_count(db, 4) == 3


def test_flashcard_generation_is_idempotent(legacy, conn, db):
    db.add_video(4)
    first, _ = legacy.cards.save_video_flashcards(conn, 4, make_cards_payload("A", n=3))
    again, created = legacy.cards.save_video_flashcards(conn, 4, make_cards_payload("B", n=5))
    assert not created and again == first
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 4") == 3


def test_regeneration_replaces_instead_of_duplicating_and_isolates_videos(legacy, conn, db):
    for vid in (1, 2, 10):
        db.add_video(vid)
    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("V1OLD", n=3))
    legacy.cards.save_video_flashcards(conn, 2, make_cards_payload("V2", n=2))
    legacy.cards.save_video_flashcards(conn, 10, make_cards_payload("V10", n=4))
    v2_before = db.all("SELECT id, front FROM flashcards WHERE video_id = 2 ORDER BY id")
    v10_before = db.all("SELECT id, front FROM flashcards WHERE video_id = 10 ORDER BY id")

    ids, created = legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("V1NEW", n=2), replace=True)

    assert created and len(ids) == 2
    fronts = [r[0] for r in db.all("SELECT front FROM flashcards WHERE video_id = 1")]
    assert len(fronts) == 2 and all(f.startswith("V1NEW") for f in fronts), "no duplicates, old cards gone"
    assert db.all("SELECT id, front FROM flashcards WHERE video_id = 2 ORDER BY id") == v2_before
    assert db.all("SELECT id, front FROM flashcards WHERE video_id = 10 ORDER BY id") == v10_before
    assert _progress_count(db, 1) == 2 and _progress_count(db, 2) == 2 and _progress_count(db, 10) == 4
    assert db.one("SELECT count(*) FROM flashcard_progress WHERE card_id NOT IN (SELECT id FROM flashcards)") == 0


def test_regeneration_resets_progress_only_for_replaced_cards(legacy, conn, db):
    db.add_video(1)
    db.add_video(2)
    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("A", n=2))
    ids2, _ = legacy.cards.save_video_flashcards(conn, 2, make_cards_payload("B", n=2))
    db.execute("UPDATE flashcard_progress SET status = 'mastered' WHERE card_id = ANY(:ids)", ids=ids2)

    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("A2", n=2), replace=True)

    assert db.one("SELECT count(*) FROM flashcard_progress WHERE status = 'mastered'") == 2, "video 2 progress kept"
    assert db.one(
        "SELECT count(*) FROM flashcard_progress p JOIN flashcards f ON f.id = p.card_id "
        "WHERE f.video_id = 1 AND p.status = 'new'"
    ) == 2


def test_failed_replace_keeps_previous_cards_and_progress(legacy, conn, db):
    db.add_video(1)
    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("OLD", n=3))
    bad = make_cards_payload("NEW", n=3)
    bad[1]["type"] = "not-a-valid-type"  # violates the CHECK constraint mid-transaction
    with pytest.raises(psycopg2.Error):
        legacy.cards.save_video_flashcards(conn, 1, bad, replace=True)
    assert [r[0] for r in db.all("SELECT front FROM flashcards WHERE video_id = 1 ORDER BY id")] == [
        "OLD front 1", "OLD front 2", "OLD front 3",
    ]
    assert _progress_count(db, 1) == 3


def test_legacy_day_cards_are_preserved(legacy, conn, db):
    db.add_video(1)
    legacy.cards.save_flashcards(conn, make_cards_payload("LEGACY", n=2), "chunks/Day-01/04. Paragraph.json", None)
    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("V1", n=2))
    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("V1B", n=2), replace=True)
    rows = db.all("SELECT front FROM flashcards WHERE video_id IS NULL ORDER BY id")
    assert rows == [("LEGACY front 1",), ("LEGACY front 2",)]
    assert legacy.cards.already_generated(conn, "chunks/Day-01/04. Paragraph.json")


def test_orphan_cards_from_the_old_cli_path_are_adopted_not_duplicated(legacy, conn, db):
    db.add_video(3)
    legacy.cards.save_flashcards(conn, make_cards_payload("CLI", n=2), "chunks/video_3.json", None)  # video_id NULL
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id IS NULL") == 2
    legacy.cards.save_video_flashcards(conn, 3, make_cards_payload("NEW", n=2))
    assert db.one("SELECT count(*) FROM flashcards") == 2
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 3") == 2


def test_cards_for_an_unknown_video_cannot_be_stored(legacy, conn, db):
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        legacy.cards.save_video_flashcards(conn, 999, make_cards_payload(n=1))


def test_deleting_a_video_cascades_only_its_cards(db, legacy, conn):
    db.add_video(1)
    db.add_video(2)
    legacy.cards.save_video_flashcards(conn, 1, make_cards_payload("A", n=2))
    legacy.cards.save_video_flashcards(conn, 2, make_cards_payload("B", n=2))
    db.execute("DELETE FROM videos WHERE id = 1")
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 2") == 2
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 1") == 0
