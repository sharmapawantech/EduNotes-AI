"""StudyMaterialService + VideoPipeline study stages (real PostgreSQL, fake Groq)."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from app.pipelines.context import VideoPipelineContext
from app.pipelines.implementations.video_pipeline import VideoPipeline
from app.pipelines.states import PipelineState
from app.pipelines.types import PipelineType, RetryPolicy
from app.services.exceptions import ResourceNotFound, ValidationError
from app.services.study_material_service import StudyMaterialService
from study_support import FakeGroq, make_cards_payload, make_quiz_payload


def _video_row(db, video_id: int):
    cols = "status, pipeline_stage, summary, quiz_status, flashcards_status, study_materials_error"
    return db.all(f"SELECT {cols} FROM videos WHERE id = :i", i=video_id)[0]


@pytest.fixture
def make_service(session_factory, real_services):
    def _make(quiz_groq=None, cards_groq=None):
        quiz_svc, card_svc, qg, fg = real_services(quiz_groq, cards_groq)
        study = StudyMaterialService(session_factory=session_factory, quiz_service=quiz_svc, flashcard_service=card_svc)
        return study, qg, fg

    return _make


# ========================================================= StudyMaterialService
async def test_success_is_recorded_on_the_video(make_service, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "sorting algorithms " * 60)
    study, _, _ = make_service(FakeGroq(make_quiz_payload(n=4)), FakeGroq(make_cards_payload(n=3)))

    result = (await study.generate(video_id=1)).data

    assert result.all_ready
    assert (result.quiz.count, result.flashcards.count) == (4, 3)
    assert not result.quiz.reused and not result.flashcards.reused
    status, stage, _, quiz_status, cards_status, error = _video_row(db, 1)
    assert (quiz_status, cards_status, error) == ("ready", "ready", None)


async def test_quiz_failure_is_reported_stored_and_does_not_block_flashcards(make_service, write_transcript, db, caplog):
    db.add_video(1)
    write_transcript(1, "sorting algorithms " * 60)
    db.execute("UPDATE videos SET summary = 'kept summary' WHERE id = 1")
    study, _, _ = make_service(FakeGroq(raise_error=RuntimeError("429 rate limited")), FakeGroq(make_cards_payload(n=3)))

    with caplog.at_level(logging.ERROR):
        result = (await study.generate(video_id=1)).data

    assert not result.all_ready
    assert result.quiz.status == "failed" and "429 rate limited" in result.quiz.error
    assert result.flashcards.status == "ready" and result.flashcards.count == 3
    assert any("429 rate limited" in r.getMessage() for r in caplog.records), "real reason must be logged"

    status, _, summary, quiz_status, cards_status, error = _video_row(db, 1)
    assert (quiz_status, cards_status) == ("failed", "ready")
    assert error.startswith("quiz: ") and "429 rate limited" in error and "flashcards" not in error
    assert (status, summary) == ("ready", "kept summary"), "a study failure must not touch the video itself"
    assert db.one("SELECT count(*) FROM quizzes") == 0, "no half-written quiz"


async def test_flashcard_failure_is_reported_independently(make_service, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "sorting algorithms " * 60)
    study, _, _ = make_service(FakeGroq(make_quiz_payload()), FakeGroq("garbage"))
    result = (await study.generate(video_id=1)).data
    assert result.quiz.status == "ready" and result.flashcards.status == "failed"
    assert "not valid JSON" in result.flashcards.error
    assert _video_row(db, 1)[3:] [:2] == ("ready", "failed")


async def test_retry_after_failure_succeeds_and_clears_the_error(make_service, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "sorting algorithms " * 60)
    quiz_groq = FakeGroq(raise_error=RuntimeError("model down"))
    study, _, _ = make_service(quiz_groq, FakeGroq(make_cards_payload(n=2)))
    await study.generate(video_id=1)
    assert _video_row(db, 1)[3] == "failed"

    quiz_groq.raise_error = None
    quiz_groq.reply = make_quiz_payload(n=3)
    # retry ONLY the quiz: flashcards (already ready) are not regenerated
    result = (await study.generate(video_id=1, flashcards=False)).data

    assert result.quiz.status == "ready" and result.flashcards is None
    _, _, _, quiz_status, cards_status, error = _video_row(db, 1)
    assert (quiz_status, cards_status, error) == ("ready", "ready", None)
    assert db.one("SELECT count(*) FROM flashcards") == 2


async def test_failure_of_one_kind_keeps_the_other_kinds_stored_error(make_service, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "sorting algorithms " * 60)
    study, _, _ = make_service(FakeGroq(raise_error=RuntimeError("quiz boom")), FakeGroq(raise_error=RuntimeError("cards boom")))
    await study.generate(video_id=1)
    lines = _video_row(db, 1)[5].splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("quiz: ") and "quiz boom" in lines[0]
    assert lines[1].startswith("flashcards: ") and "cards boom" in lines[1]
    assert "[quiz]" not in lines[0], "wrapper prefixes are stripped; only the root cause is stored"

    study._quiz_service._gateway_manager._gws["quiz"]._groq_client = FakeGroq(make_quiz_payload())
    await study.generate(video_id=1, flashcards=False)  # fix only the quiz
    lines = _video_row(db, 1)[5].splitlines()
    assert len(lines) == 1 and lines[0].startswith("flashcards: ") and "cards boom" in lines[0]


async def test_repeated_runs_do_not_duplicate(make_service, write_transcript, db):
    db.add_video(1)
    write_transcript(1, "sorting algorithms " * 60)
    quiz_groq, cards_groq = FakeGroq(make_quiz_payload(n=4)), FakeGroq(make_cards_payload(n=3))
    study, _, _ = make_service(quiz_groq, cards_groq)

    await study.generate(video_id=1)
    second = (await study.generate(video_id=1)).data

    assert second.quiz.reused and second.flashcards.reused
    assert (len(quiz_groq.calls), len(cards_groq.calls)) == (1, 1)
    assert db.one("SELECT count(*) FROM quizzes") == 1
    assert db.one("SELECT count(*) FROM quiz_questions") == 4
    assert db.one("SELECT count(*) FROM flashcards") == 3


async def test_force_replaces_only_this_video(make_service, write_transcript, db):
    for vid in (1, 2):
        db.add_video(vid)
        write_transcript(vid, f"subject{vid} " * 60)
    study, qg, _ = make_service(FakeGroq(make_quiz_payload("V", n=3)), FakeGroq(make_cards_payload("V", n=3)))
    await study.generate(video_id=1)
    await study.generate(video_id=2)
    before = db.all("SELECT id FROM flashcards WHERE video_id = 2 ORDER BY id")
    quiz2_before = db.one("SELECT id FROM quizzes WHERE video_id = 2")

    result = (await study.generate(video_id=1, force=True)).data

    assert not result.quiz.reused and not result.flashcards.reused
    assert db.all("SELECT id FROM flashcards WHERE video_id = 2 ORDER BY id") == before
    assert db.one("SELECT id FROM quizzes WHERE video_id = 2") == quiz2_before
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 1") == 3
    assert db.one("SELECT count(*) FROM quizzes") == 2


async def test_unknown_video_and_empty_request(make_service, db):
    study, _, _ = make_service()
    with pytest.raises(ResourceNotFound):
        await study.generate(video_id=404)
    db.add_video(1)
    with pytest.raises(ValidationError):
        await study.generate(video_id=1, quiz=False, flashcards=False)


async def test_missing_transcript_is_a_recorded_failure_not_a_crash(make_service, db):
    db.add_video(1)  # no chunk file
    study, _, _ = make_service()
    result = (await study.generate(video_id=1)).data
    assert result.quiz.status == result.flashcards.status == "failed"
    assert "No usable transcript" in result.quiz.error
    assert _video_row(db, 1)[0] == "ready"


# =============================================================== pipeline
def _pipeline(video_id: int, session_factory, study_service) -> VideoPipeline:
    pipeline = VideoPipeline(
        context=VideoPipelineContext(
            pipeline_id=f"video-{video_id}",
            pipeline_type=PipelineType.VIDEO_PROCESSING,
            video_id=str(video_id),
            source_object_key=f"videos/{video_id}.mp4",
        ),
        retry_policy=RetryPolicy(max_attempts=1),
    )
    pipeline._video_id_int = video_id
    pipeline._session_factory = session_factory
    pipeline._study_service = study_service
    pipeline._engine = SimpleNamespace(stage_results=[])
    pipeline._initialized = True

    async def _no_summary() -> None:  # summary generation is out of scope here
        return None

    pipeline._run_optional_summary = _no_summary  # type: ignore[method-assign]
    # the transcript/index stages already ran: resume at READY_FOR_QUERY
    pipeline._state_machine.restore(PipelineState.READY_FOR_QUERY, ())
    return pipeline


class RecordingStudyService:
    def __init__(self, *, fail: str | None = None, raise_exc: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.fail, self.raise_exc = fail, raise_exc

    async def generate(self, *, video_id, force=False, quiz=True, flashcards=True):
        self.calls.append({"video_id": video_id, "force": force, "quiz": quiz, "flashcards": flashcards})
        if self.raise_exc:
            raise self.raise_exc
        from app.services.study_material_service import StudyMaterialOutcome, StudyMaterialsResult

        def outcome(kind):
            if self.fail == kind:
                return StudyMaterialOutcome(kind, "failed", error=f"{kind} exploded")
            return StudyMaterialOutcome(kind, "ready", count=1)

        data = StudyMaterialsResult(
            video_id=video_id,
            quiz=outcome("quiz") if quiz else None,
            flashcards=outcome("flashcards") if flashcards else None,
        )
        return SimpleNamespace(data=data)


async def test_pipeline_invokes_per_video_generation(session_factory, db):
    db.add_video(7)
    service = RecordingStudyService()
    pipeline = _pipeline(7, session_factory, service)

    result = await pipeline.execute()

    assert result.success and result.final_state == PipelineState.COMPLETED
    assert service.calls == [
        {"video_id": 7, "force": False, "quiz": True, "flashcards": False},
        {"video_id": 7, "force": False, "quiz": False, "flashcards": True},
    ]
    assert _video_row(db, 7)[:2] == ("ready", "completed")


@pytest.mark.parametrize("fail", ["quiz", "flashcards"])
async def test_pipeline_study_failure_is_visible_and_does_not_corrupt_the_video(session_factory, db, caplog, fail):
    db.add_video(7)
    db.execute("UPDATE videos SET summary = 'good summary' WHERE id = 7")
    pipeline = _pipeline(7, session_factory, RecordingStudyService(fail=fail))

    with caplog.at_level(logging.ERROR):
        result = await pipeline.execute()

    assert result.final_state == PipelineState.COMPLETED
    status, stage, summary, *_ = _video_row(db, 7)
    assert (status, stage, summary) == ("ready", "completed", "good summary")
    assert any(f"{fail} exploded" in r.getMessage() and "FAILED" in r.getMessage() for r in caplog.records)


async def test_pipeline_survives_the_study_service_itself_raising(session_factory, db, caplog):
    db.add_video(7)
    pipeline = _pipeline(7, session_factory, RecordingStudyService(raise_exc=RuntimeError("service crashed")))
    with caplog.at_level(logging.ERROR):
        result = await pipeline.execute()
    assert result.final_state == PipelineState.COMPLETED
    assert _video_row(db, 7)[0] == "ready"
    assert any("service crashed" in r.getMessage() for r in caplog.records)


async def test_pipeline_end_to_end_generation_and_retry_without_duplicates(
    make_service, session_factory, write_transcript, db
):
    db.add_video(7)
    write_transcript(7, "graph traversal breadth first search " * 40)
    quiz_groq, cards_groq = FakeGroq(make_quiz_payload(n=5)), FakeGroq(make_cards_payload(n=4))
    study, _, _ = make_service(quiz_groq, cards_groq)

    first = await _pipeline(7, session_factory, study).execute()
    assert first.success
    assert _video_row(db, 7)[3:] == ("ready", "ready", None)
    assert db.all("SELECT video_id FROM quizzes") == [(7,)]
    assert db.one("SELECT count(*) FROM quiz_questions") == 5
    assert db.one("SELECT count(*) FROM flashcards WHERE video_id = 7") == 4

    # a pipeline retry (e.g. owner pressed "retry") must not duplicate or re-bill
    second = await _pipeline(7, session_factory, study).execute()
    assert second.success
    assert (len(quiz_groq.calls), len(cards_groq.calls)) == (1, 1)
    assert db.one("SELECT count(*) FROM quizzes") == 1
    assert db.one("SELECT count(*) FROM flashcards") == 4


async def test_pipeline_end_to_end_with_ai_failure_reports_truthfully(
    make_service, session_factory, write_transcript, db
):
    db.add_video(7)
    write_transcript(7, "graph traversal " * 60)
    study, _, _ = make_service(FakeGroq(raise_error=RuntimeError("quota exceeded")), FakeGroq(make_cards_payload(n=2)))

    result = await _pipeline(7, session_factory, study).execute()

    assert result.success, "the video itself still completes"
    status, _, _, quiz_status, cards_status, error = _video_row(db, 7)
    assert (status, quiz_status, cards_status) == ("ready", "failed", "ready")
    assert "quota exceeded" in error
    assert db.one("SELECT count(*) FROM quizzes") == 0
