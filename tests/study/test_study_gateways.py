"""QuizGateway / FlashcardsGateway per-video path (fake Groq, real PostgreSQL)."""

from __future__ import annotations

import pytest

from app.gateways.exceptions import GatewayValidationError, LegacyModuleError
from study_support import FakeGroq, make_cards_payload, make_quiz_payload


# ================================================================== quiz
async def test_generate_quiz_for_a_new_video(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "photosynthesis converts light into chemical energy " * 20)
    groq = FakeGroq(make_quiz_payload("P", n=5))
    quiz_gw, _ = make_gateways(quiz_groq=groq)

    result = await quiz_gw.generate_quiz(video_id=1)

    assert result.video_id == 1 and not result.reused
    assert len(result.questions) == 5
    assert db.all("SELECT video_id, day FROM quizzes") == [(1, -1)]
    assert db.one("SELECT count(*) FROM quiz_questions") == 5
    assert "photosynthesis" in groq.last_user_prompt
    assert "Video 1" in groq.last_user_prompt and "Day -1" not in groq.last_user_prompt


async def test_quiz_prompt_contains_only_that_videos_transcript(make_gateways, write_transcript, db):
    for vid, word in ((1, "mitochondria"), (2, "ribosome"), (10, "nucleolus")):
        db.add_video(vid)
        write_transcript(vid, f"{word} " * 80)
    groq = FakeGroq(make_quiz_payload())
    quiz_gw, _ = make_gateways(quiz_groq=groq)

    await quiz_gw.generate_quiz(video_id=2)
    prompt = groq.last_user_prompt
    assert "ribosome" in prompt and "mitochondria" not in prompt and "nucleolus" not in prompt

    await quiz_gw.generate_quiz(video_id=1)
    prompt = groq.last_user_prompt
    assert "mitochondria" in prompt and "ribosome" not in prompt and "nucleolus" not in prompt


async def test_repeat_generation_reuses_the_quiz_and_makes_no_ai_call(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "recursion " * 80)
    groq = FakeGroq(make_quiz_payload())
    quiz_gw, _ = make_gateways(quiz_groq=groq)

    first = await quiz_gw.generate_quiz(video_id=1)
    second = await quiz_gw.generate_quiz(video_id=1)

    assert len(groq.calls) == 1, "retry must not pay for another AI call"
    assert second.reused and second.quiz_id == first.quiz_id
    assert db.one("SELECT count(*) FROM quizzes") == 1
    assert db.one("SELECT count(*) FROM quiz_questions") == len(first.questions)


async def test_force_regenerates_in_place_without_duplicates(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "recursion " * 80)
    groq = FakeGroq(make_quiz_payload("OLD", n=3))
    quiz_gw, _ = make_gateways(quiz_groq=groq)
    await quiz_gw.generate_quiz(video_id=1)

    groq.reply = make_quiz_payload("NEW", n=2)
    result = await quiz_gw.generate_quiz(video_id=1, force=True)

    assert result.was_regenerated and not result.reused
    assert [q.question[:3] for q in result.questions] == ["NEW", "NEW"]
    assert db.one("SELECT count(*) FROM quizzes") == 1
    assert db.one("SELECT count(*) FROM quiz_questions") == 2


async def test_existing_legacy_quiz_is_preserved(make_gateways, write_transcript, legacy, conn, db):
    db.add_video(3)
    write_transcript(3, "closures " * 80)
    legacy_id = legacy.quiz.save_quiz(conn, 3, make_quiz_payload("LEGACY", n=2))  # legacy Day 3
    quiz_gw, _ = make_gateways()

    await quiz_gw.generate_quiz(video_id=3)
    await quiz_gw.generate_quiz(video_id=3, force=True)

    assert db.one("SELECT count(*) FROM quiz_questions WHERE quiz_id = :i", i=legacy_id) == 2
    assert db.all("SELECT day, video_id FROM quizzes ORDER BY id") == [(3, None), (-3, 3)]


async def test_ai_failure_reports_the_real_reason_and_writes_nothing(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "recursion " * 80)
    quiz_gw, _ = make_gateways(quiz_groq=FakeGroq(raise_error=RuntimeError("429 rate limited")))
    with pytest.raises(LegacyModuleError, match="429 rate limited"):
        await quiz_gw.generate_quiz(video_id=1)
    assert db.one("SELECT count(*) FROM quizzes") == 0

    quiz_gw, _ = make_gateways(quiz_groq=FakeGroq("this is not json"))
    with pytest.raises(LegacyModuleError, match="not valid JSON"):
        await quiz_gw.generate_quiz(video_id=1)


async def test_failed_forced_regeneration_keeps_the_old_quiz(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "recursion " * 80)
    groq = FakeGroq(make_quiz_payload("KEEP", n=3))
    quiz_gw, _ = make_gateways(quiz_groq=groq)
    await quiz_gw.generate_quiz(video_id=1)

    groq.raise_error = RuntimeError("model overloaded")
    with pytest.raises(LegacyModuleError):
        await quiz_gw.generate_quiz(video_id=1, force=True)

    assert db.one("SELECT count(*) FROM quiz_questions") == 3
    assert db.one("SELECT question FROM quiz_questions ORDER BY id LIMIT 1").startswith("KEEP")


async def test_quiz_input_validation(make_gateways, write_transcript, db):
    quiz_gw, _ = make_gateways()
    with pytest.raises(GatewayValidationError, match="exactly one"):
        await quiz_gw.generate_quiz()
    with pytest.raises(GatewayValidationError, match="exactly one"):
        await quiz_gw.generate_quiz(day=1, video_id=1)
    with pytest.raises(GatewayValidationError):
        await quiz_gw.generate_quiz(video_id=0)
    with pytest.raises(GatewayValidationError, match="No usable transcript"):
        await quiz_gw.generate_quiz(video_id=42)  # no chunk file
    write_transcript(42, "orphan transcript " * 30)
    with pytest.raises(GatewayValidationError, match="does not exist"):
        await quiz_gw.generate_quiz(video_id=42)  # file exists, but no such video row


async def test_fetch_video_quiz_does_not_generate(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "recursion " * 80)
    groq = FakeGroq(make_quiz_payload())
    quiz_gw, _ = make_gateways(quiz_groq=groq)
    assert await quiz_gw.fetch_video_quiz(video_id=1) is None
    assert groq.calls == []
    await quiz_gw.generate_quiz(video_id=1)
    assert (await quiz_gw.fetch_video_quiz(video_id=1)).video_id == 1


# ============================================================= flashcards
async def test_generate_flashcards_for_a_new_video(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "binary search halves the range each step " * 20)
    groq = FakeGroq(make_cards_payload("BS", n=4))
    _, cards_gw = make_gateways(cards_groq=groq)

    result = await cards_gw.generate_flashcards(video_id=1)

    assert result.video_id == 1 and not result.reused and result.processed_file_count == 1
    assert len(result.cards) == 4
    assert db.all("SELECT DISTINCT video_id, chunk_source FROM flashcards") == [(1, "chunks/video_1.json")]
    assert "binary search" in groq.calls[0]["messages"][1]["content"]


async def test_flashcard_regeneration_has_no_duplicates_and_leaves_other_videos(make_gateways, write_transcript, db):
    for vid in (1, 2):
        db.add_video(vid)
        write_transcript(vid, f"topic{vid} " * 80)
    groq = FakeGroq(make_cards_payload("OLD", n=3))
    _, cards_gw = make_gateways(cards_groq=groq)
    await cards_gw.generate_flashcards(video_id=1)
    groq.reply = make_cards_payload("TWO", n=2)
    await cards_gw.generate_flashcards(video_id=2)
    video2_before = db.all("SELECT id, front FROM flashcards WHERE video_id = 2 ORDER BY id")

    groq.reply = make_cards_payload("NEW", n=5)
    result = await cards_gw.generate_flashcards(video_id=1, force=True)

    assert len(result.cards) == 5
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 1") == 5
    assert all(r[0].startswith("NEW") for r in db.all("SELECT front FROM flashcards WHERE video_id = 1"))
    assert db.all("SELECT id, front FROM flashcards WHERE video_id = 2 ORDER BY id") == video2_before


async def test_flashcard_retry_reuses_existing_cards(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "topic " * 80)
    groq = FakeGroq(make_cards_payload(n=3))
    _, cards_gw = make_gateways(cards_groq=groq)
    first = await cards_gw.generate_flashcards(video_id=1)
    second = await cards_gw.generate_flashcards(video_id=1)
    assert len(groq.calls) == 1
    assert second.reused and [c.card_id for c in second.cards] == [c.card_id for c in first.cards]
    assert db.one("SELECT count(*) FROM flashcards") == 3


async def test_flashcard_failure_reports_real_reason_and_keeps_old_cards(make_gateways, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "topic " * 80)
    groq = FakeGroq(make_cards_payload("KEEP", n=2))
    _, cards_gw = make_gateways(cards_groq=groq)
    await cards_gw.generate_flashcards(video_id=1)

    groq.reply = "```not json```"
    with pytest.raises(LegacyModuleError, match="not valid JSON"):
        await cards_gw.generate_flashcards(video_id=1, force=True)
    groq.raise_error = RuntimeError("503 upstream")
    with pytest.raises(LegacyModuleError, match="503 upstream"):
        await cards_gw.generate_flashcards(video_id=1, force=True)

    assert [r[0] for r in db.all("SELECT front FROM flashcards ORDER BY id")] == ["KEEP front 1", "KEEP front 2"]


async def test_flashcard_input_validation(make_gateways, write_transcript, legacy, db):
    _, cards_gw = make_gateways()
    with pytest.raises(GatewayValidationError):
        await cards_gw.generate_flashcards(video_id=0)
    with pytest.raises(GatewayValidationError, match="cannot be combined"):
        await cards_gw.generate_flashcards(video_id=1, day=1)
    with pytest.raises(GatewayValidationError, match="No usable transcript"):
        await cards_gw.generate_flashcards(video_id=9)
    write_transcript(9, "orphan " * 40)
    with pytest.raises(GatewayValidationError, match="does not exist"):
        await cards_gw.generate_flashcards(video_id=9)


async def test_legacy_day_flashcard_path_is_unchanged(make_gateways, legacy, chunks_dir, db):
    """The old day/video_number validation still behaves as before."""
    _, cards_gw = make_gateways()
    with pytest.raises(GatewayValidationError, match="No transcript chunk files matched"):
        await cards_gw.generate_flashcards(day=1, video_number=1)
