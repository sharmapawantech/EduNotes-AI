"""Quiz request/response schemas."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

__all__ = [
    "QuizGenerateRequest",
    "QuizQuestionResponse",
    "QuizGenerateResponse",
    "QuizAnswerRequest",
    "QuizSubmitRequest",
    "QuizAttemptResultResponse",
    "LeaderboardEntryResponse",
    "QuizHistoryResponse",
    "QuizStatisticsResponse",
]


class QuizGenerateRequest(BaseModel):
    """Request body for generating (or reusing) a day's quiz."""

    day: int = Field(ge=1)
    force: bool = Field(default=False, description="Delete and regenerate an existing quiz.")


class QuizQuestionResponse(BaseModel):
    """A single quiz question, without revealing the correct option."""

    index: int = Field(description="1-indexed position of this question within the quiz.")
    question: str
    options: dict[str, str]
    difficulty: str


class QuizGenerateResponse(BaseModel):
    """A quiz: a legacy day-based quiz (``day`` set) or a video's quiz (``video_id`` set)."""

    day: Optional[int] = Field(default=None, description="Course day (legacy day-based quizzes only).")
    video_id: Optional[int] = Field(default=None, description="EduNotes video (per-video quizzes only).")
    quiz_id: int
    title: str
    questions: list[QuizQuestionResponse]
    was_regenerated: bool


class QuizAnswerRequest(BaseModel):
    """A single submitted quiz answer."""

    question_id: int
    selected_option: str = Field(min_length=1, max_length=1)


class QuizSubmitRequest(BaseModel):
    """Request body for submitting a completed quiz attempt."""

    day: int = Field(ge=1)
    student_name: str = Field(min_length=1)
    roll_number: str = Field(min_length=1)
    answers: list[QuizAnswerRequest] = Field(min_length=1)


class QuizAttemptResultResponse(BaseModel):
    """Outcome of grading a completed quiz attempt."""

    day: int
    student_name: str
    roll_number: str
    score: int
    total_questions: int
    passed: bool
    is_new_best: bool
    previous_best_score: Optional[int]
    per_question_results: list[bool]


class LeaderboardEntryResponse(BaseModel):
    """A single leaderboard row."""

    rank: int
    student_name: str
    roll_number: str
    best_score: int
    passed: bool


class QuizHistoryResponse(BaseModel):
    """A student's best recorded score for a day's quiz."""

    day: int
    student_name: str
    roll_number: str
    best_score: Optional[int]


class QuizStatisticsResponse(BaseModel):
    """Quiz statistics/leaderboard for a day."""

    day: int
    entries: list[LeaderboardEntryResponse]
