"""Quiz routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.rate_limit import rate_limit
from app.api.dependencies import get_quiz_service, require_owner
from app.database.models.user import User
from app.gateways import QuizAttemptAnswer
from app.schemas.quiz import (
    LeaderboardEntryResponse,
    QuizAttemptResultResponse,
    QuizGenerateRequest,
    QuizGenerateResponse,
    QuizHistoryResponse,
    QuizQuestionResponse,
    QuizStatisticsResponse,
    QuizSubmitRequest,
)
from app.services import QuizService

__all__ = ["router"]

router = APIRouter(prefix="/quizzes", tags=["Quizzes"])


@router.post(
    "/generate",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=QuizGenerateResponse,
    summary="Generate a day's quiz",
)
async def generate_quiz(
    payload: QuizGenerateRequest,
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> QuizGenerateResponse:
    """Generate (or reuse) the quiz for a course day.

    Args:
        payload: The generation request.
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.

    Returns:
        The generated (or reused) quiz.
    """
    result = await quiz_service.generate(day=payload.day, force=payload.force)
    data = result.data
    return QuizGenerateResponse(
        day=data.day,
        quiz_id=data.quiz_id,
        title=data.title,
        was_regenerated=data.was_regenerated,
        questions=[
            QuizQuestionResponse(
                index=index,
                question=question.question,
                options=question.options,
                difficulty=question.difficulty,
            )
            for index, question in enumerate(data.questions, start=1)
        ],
    )


@router.post(
    "/submit",
    response_model=QuizAttemptResultResponse,
    summary="Submit a quiz attempt",
)
async def submit_quiz(
    payload: QuizSubmitRequest,
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> QuizAttemptResultResponse:
    """Submit and grade a completed quiz attempt.

    Args:
        payload: The submitted attempt.
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.

    Returns:
        The graded attempt outcome.
    """
    answers = [
        QuizAttemptAnswer(question_id=answer.question_id, selected_option=answer.selected_option)
        for answer in payload.answers
    ]
    result = await quiz_service.submit(
        day=payload.day,
        student_name=payload.student_name,
        roll_number=payload.roll_number,
        answers=answers,
    )
    data = result.data
    return QuizAttemptResultResponse(
        day=data.day,
        student_name=data.student_name,
        roll_number=data.roll_number,
        score=data.score,
        total_questions=data.total_questions,
        passed=data.passed,
        is_new_best=data.is_new_best,
        previous_best_score=data.previous_best_score,
        per_question_results=list(data.per_question_results),
    )


@router.get(
    "/history",
    response_model=QuizHistoryResponse,
    summary="Fetch a student's best quiz score",
)
async def quiz_history(
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
    day: Annotated[int, Query(ge=1)],
    student_name: Annotated[str, Query(min_length=1)],
    roll_number: Annotated[str, Query(min_length=1)],
) -> QuizHistoryResponse:
    """Fetch a student's best recorded score for a day's quiz.

    Args:
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.
        day: The course day.
        student_name: Name of the student.
        roll_number: Roll/ID number of the student.

    Returns:
        The student's best score, or ``None`` if they have no
        attempts on record.
    """
    result = await quiz_service.history(day=day, student_name=student_name, roll_number=roll_number)
    return QuizHistoryResponse(day=day, student_name=student_name, roll_number=roll_number, best_score=result.data)


@router.get(
    "/day/{day}",
    response_model=QuizGenerateResponse,
    summary="Get quiz by course day",
)
async def get_quiz_by_day(
    day: int,
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> QuizGenerateResponse:
    """Fetch the quiz for a specific course day.

    Args:
        day: The course day to fetch quiz for.
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.

    Returns:
        The quiz for the specified day.
    """
    result = await quiz_service.generate(day=day, force=False)
    data = result.data
    return QuizGenerateResponse(
        day=data.day,
        quiz_id=data.quiz_id,
        title=data.title,
        was_regenerated=data.was_regenerated,
        questions=[
            QuizQuestionResponse(
                index=index,
                question=question.question,
                options=question.options,
                difficulty=question.difficulty,
            )
            for index, question in enumerate(data.questions, start=1)
        ],
    )


@router.get(
    "/statistics",
    response_model=QuizStatisticsResponse,
    summary="Get quiz leaderboard for a day",
)
async def get_quiz_statistics(
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
    day: Annotated[int, Query(ge=1)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> QuizStatisticsResponse:
    """Fetch the ranked leaderboard for a day's quiz.

    Args:
        day: The course day to fetch statistics for.
        limit: Maximum number of leaderboard entries to return.
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.

    Returns:
        The ranked leaderboard for the day.
    """
    result = await quiz_service.statistics(day=day, limit=limit)
    data = result.data
    return QuizStatisticsResponse(
        day=day,
        entries=[
            LeaderboardEntryResponse(
                rank=index + 1,
                student_name=entry.student_name,
                roll_number=entry.roll_number,
                best_score=entry.best_score,
                passed=entry.passed,
            )
            for index, entry in enumerate(data)
        ],
    )


@router.get(
    "/my-scores",
    response_model=list[QuizHistoryResponse],
    summary="Get current user's quiz scores",
)
async def get_my_quiz_scores(
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> list[QuizHistoryResponse]:
    """Fetch the current user's quiz attempt history.

    Args:
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.

    Returns:
        List of the user's quiz scores.
    """
    # Legacy quiz attempts are keyed by (student_name, roll_number). The
    # ``User`` model has no roll number (and its display name is
    # ``full_name``, not ``name``), so attempts cannot yet be linked to an
    # account. Until attempts are keyed by ``user.id`` this returns an
    # empty list instead of raising ``AttributeError`` (HTTP 500).
    return []


@router.get(
    "/{video_id}",
    response_model=QuizGenerateResponse,
    summary="Fetch a video's quiz",
    description="Returns the quiz stored for this EduNotes video (question text and options only). "
    "It never generates anything: use POST /videos/{video_id}/study-materials to (re)generate. "
    "Legacy day-based quizzes remain available under /quizzes/day/{day}.",
)
async def get_quiz(
    video_id: int,
    quiz_service: Annotated[QuizService, Depends(get_quiz_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> QuizGenerateResponse:
    """Fetch the stored quiz of a video (owner only).

    Args:
        video_id: The EduNotes video id.
        quiz_service: The ready quiz service.
        _current_user: The authenticated caller.

    Returns:
        The video's quiz without the answer key.

    Raises:
        HTTPException: 404 if the video has no quiz yet.
    """
    result = await quiz_service.get_for_video(video_id=video_id)
    data = result.data
    if data is None:
        raise HTTPException(status_code=404, detail="No quiz has been generated for this video yet.")
    return QuizGenerateResponse(
        video_id=data.video_id,
        quiz_id=data.quiz_id,
        title=data.title,
        was_regenerated=data.was_regenerated,
        questions=[
            QuizQuestionResponse(
                index=index,
                question=question.question,
                options=question.options,
                difficulty=question.difficulty,
            )
            for index, question in enumerate(data.questions, start=1)
        ],
    )
