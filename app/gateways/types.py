"""Shared type definitions for the gateway layer.

This module defines the vocabulary shared between
:mod:`app.gateways.base`, the registry, the factory, the manager, and
every specialized gateway. It contains data shapes only — no calls
into legacy modules, no I/O, and no business logic.

All result dataclasses are immutable (``frozen=True``) so that a
normalized result handed to calling code cannot be mutated out from
under the gateway that produced it. Every dataclass here represents
the *normalized* (enterprise-facing) shape of data — never the raw
dict/tuple shapes the legacy modules happen to use internally.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

__all__ = [
    "GatewayType",
    "GatewayHealthStatus",
    "GatewayHealth",
    "TranscriptSegment",
    "TranscriptionResult",
    "EmbeddingIndexResult",
    "RetrievedChunk",
    "RetrievalResult",
    "QuizQuestion",
    "QuizGenerationResult",
    "Flashcard",
    "FlashcardGenerationResult",
    "ReviewCard",
    "ReviewGrade",
    "ReviewOutcome",
    "ReviewStats",
    "DayReviewStats",
    "QuizAttemptAnswer",
    "QuizAttemptResult",
    "LeaderboardEntry",
    "QuizExportResult",
]


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class GatewayType(str, Enum):
    """Identifies which gateway implementation a request refers to.

    Defined as an enum (rather than a bare string) so that
    :mod:`app.gateways.registry` has a closed, typed set of keys to
    map against.
    """

    TRANSCRIPTION = "transcription"
    EMBEDDINGS = "embeddings"
    RETRIEVAL = "retrieval"
    QUIZ = "quiz"
    FLASHCARDS = "flashcards"
    REVIEW = "review"
    ATTEMPTS = "attempts"


class GatewayHealthStatus(str, Enum):
    """Coarse-grained health state of a gateway implementation."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class GatewayHealth:
    """Result of a gateway health check.

    Attributes:
        status: The coarse-grained health state.
        gateway_type: Which gateway implementation was checked.
        detail: Optional human-readable detail (e.g. an error summary).
        checked_at: When the health check was performed.
    """

    status: GatewayHealthStatus
    gateway_type: GatewayType
    detail: Optional[str] = None
    checked_at: datetime = field(default_factory=_utc_now)


# ──────────────────────────────────────────────────────────────────
# Transcription
# ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """A single normalized, time-aligned transcript segment.

    Attributes:
        start_seconds: Segment start offset, in seconds.
        end_seconds: Segment end offset, in seconds.
        text: The transcribed (and, per the legacy pipeline,
            translated-to-English) text for this segment.
    """

    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    """Normalized outcome of transcribing/translating a media file.

    Attributes:
        source_file: Path (relative to the legacy media root) of the
            file that was transcribed.
        full_text: The complete transcript as a single string.
        segments: Time-aligned transcript segments, in order.
        language: Source language code passed to the legacy engine.
        task: Legacy engine task performed (``"transcribe"`` or
            ``"translate"``).
        output_path: Path of the JSON artifact the legacy module wrote
            to disk, if any.
    """

    source_file: str
    full_text: str
    segments: tuple[TranscriptSegment, ...]
    language: str
    task: str
    output_path: Optional[str] = None


# ──────────────────────────────────────────────────────────────────
# Embeddings
# ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class EmbeddingIndexResult:
    """Normalized outcome of building/refreshing the vector index.

    Attributes:
        chunk_count: Number of merged text chunks embedded and indexed.
        vector_dimension: Dimensionality of each embedding vector.
        source_file_count: Number of source transcript JSON files that
            were scanned.
        skipped_file_count: Number of source files skipped due to load
            errors.
        chunk_size_sentences: Sentences-per-chunk setting used to
            build this index.
        index_path: Filesystem path of the written FAISS index.
        metadata_path: Filesystem path of the written chunk metadata.
    """

    chunk_count: int
    vector_dimension: int
    source_file_count: int
    skipped_file_count: int
    chunk_size_sentences: int
    index_path: str
    metadata_path: str


# ──────────────────────────────────────────────────────────────────
# Retrieval
# ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """A single normalized retrieved context chunk.

    Attributes:
        text: The chunk's merged transcript text.
        source: Identifier of the source video/transcript the chunk
            came from.
        start_seconds: Start offset of the chunk within its source.
        end_seconds: End offset of the chunk within its source.
        relevance_score: Cosine similarity between the query and the
            chunk, clipped to ``[0.0, 1.0]`` (higher is more relevant).
        video_id: EduNotes video the chunk belongs to (from the index
            metadata), used for per-video attribution.
        title: Title of that video as stored in the index metadata.
    """

    text: str
    source: str
    start_seconds: float
    end_seconds: float
    relevance_score: float
    video_id: Optional[int] = None
    title: Optional[str] = None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """Normalized outcome of a retrieval-augmented query.

    Attributes:
        query: The original query as submitted by the caller.
        expanded_query: The AI-expanded search query actually used
            against the vector index.
        answer: The generated natural-language answer.
        chunks: The context chunks used to ground ``answer``, ordered
            by relevance.
        answer_mode: ``"generated"`` (LLM answer from the excerpts),
            ``"excerpt"`` (best excerpt returned because no LLM answer
            was available) or ``"no_context"`` (nothing relevant found).
        unverified_timestamps: Timestamps the LLM cited that do not fall
            inside any retrieved chunk (possible fabrication).
    """

    query: str
    expanded_query: str
    answer: str
    chunks: tuple[RetrievedChunk, ...]
    answer_mode: str = "generated"
    unverified_timestamps: tuple[str, ...] = ()


# ──────────────────────────────────────────────────────────────────
# Quiz generation
# ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class QuizQuestion:
    """A single normalized multiple-choice quiz question.

    Attributes:
        question: The question text.
        options: Mapping of option letter (``"A"``-``"D"``) to option
            text.
        correct_option: The letter of the correct option.
        explanation: Brief explanation of why ``correct_option`` is
            correct.
        difficulty: Difficulty tier (``"easy"``, ``"medium"``, or
            ``"hard"``).
    """

    question: str
    options: dict[str, str]
    correct_option: str
    explanation: str
    difficulty: str


@dataclass(frozen=True, slots=True)
class QuizGenerationResult:
    """Normalized outcome of generating (or reusing) a day's quiz.

    Attributes:
        day: The course day this quiz covers.
        quiz_id: Persisted identifier of the quiz, as assigned by the
            legacy module's storage.
        title: Human-readable quiz title.
        questions: The quiz's questions, in presentation order.
        was_regenerated: Whether an existing quiz was deleted and
            regenerated (``True``) or newly created (``True`` as
            well) versus reused unchanged (``False``).
        video_id: EduNotes video this quiz belongs to (per-video quizzes
            only; ``None`` for legacy day-based quizzes). For a video quiz
            ``day`` is an internal storage key (the negative video id).
        reused: ``True`` when an existing quiz was returned unchanged.
    """

    day: int
    quiz_id: int
    title: str
    questions: tuple[QuizQuestion, ...]
    was_regenerated: bool
    video_id: Optional[int] = None
    reused: bool = False


# ──────────────────────────────────────────────────────────────────
# Flashcards
# ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class Flashcard:
    """A single normalized flashcard.

    Attributes:
        card_id: Persisted identifier of the flashcard.
        front: The prompt/question side of the card.
        back: The answer side of the card (may contain code).
        card_type: ``"concept"`` or ``"code"``.
        difficulty: Difficulty tier (``"easy"``, ``"medium"``, or
            ``"hard"``).
        source: Identifier of the source transcript chunk the card was
            generated from.
    """

    card_id: Optional[int]
    front: str
    back: str
    card_type: str
    difficulty: str
    source: str


@dataclass(frozen=True, slots=True)
class FlashcardGenerationResult:
    """Normalized outcome of generating flashcards for one or more chunks.

    Attributes:
        cards: Every flashcard generated across all processed source
            files.
        processed_file_count: Number of source transcript files that
            were processed.
        skipped_file_count: Number of source files skipped because
            flashcards already existed for them (and ``force`` was not
            set).
        video_id: EduNotes video the cards belong to (per-video path only).
        reused: ``True`` when the video's existing cards were returned
            unchanged instead of being regenerated.
    """

    cards: tuple[Flashcard, ...]
    processed_file_count: int
    skipped_file_count: int
    video_id: Optional[int] = None
    reused: bool = False


# ──────────────────────────────────────────────────────────────────
# Flashcard review
# ──────────────────────────────────────────────────────────────────
class ReviewGrade(str, Enum):
    """Self-assessed recall grade for a reviewed flashcard."""

    AGAIN = "again"
    HARD = "hard"
    EASY = "easy"


@dataclass(frozen=True, slots=True)
class ReviewCard:
    """A single normalized flashcard due for spaced-repetition review.

    Attributes:
        card_id: Persisted identifier of the flashcard.
        front: The prompt/question side of the card.
        back: The answer side of the card.
        card_type: ``"concept"`` or ``"code"``.
        difficulty: Difficulty tier of the card.
        source: Identifier of the source transcript chunk.
        status: Current review status (``"new"``, ``"learning"``, or
            ``"mastered"``).
    """

    card_id: int
    front: str
    back: str
    card_type: str
    difficulty: str
    source: str
    status: str


@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    """Normalized outcome of recording a single flashcard review.

    Attributes:
        card_id: Identifier of the card that was reviewed.
        grade: The self-assessed recall grade recorded.
        new_status: The card's status after this review.
        next_review_at: When the card next becomes due.
    """

    card_id: int
    grade: ReviewGrade
    new_status: str
    next_review_at: datetime


@dataclass(frozen=True, slots=True)
class DayReviewStats:
    """Per-source-video review progress.

    Attributes:
        source: Identifier of the source transcript chunk/video.
        total_cards: Total flashcards generated for this source.
        mastered_cards: Flashcards currently in ``"mastered"`` status.
    """

    source: str
    total_cards: int
    mastered_cards: int


@dataclass(frozen=True, slots=True)
class ReviewStats:
    """Normalized overall flashcard review progress.

    Attributes:
        total_cards: Total flashcards tracked.
        new_cards: Flashcards never reviewed.
        learning_cards: Flashcards in progress.
        mastered_cards: Flashcards fully mastered.
        due_now_cards: Flashcards currently due for review.
        by_source: Per-source breakdown, in source order.
    """

    total_cards: int
    new_cards: int
    learning_cards: int
    mastered_cards: int
    due_now_cards: int
    by_source: tuple[DayReviewStats, ...] = field(default_factory=tuple)


# ──────────────────────────────────────────────────────────────────
# Quiz attempts
# ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class QuizAttemptAnswer:
    """A single submitted answer within a quiz attempt.

    Attributes:
        question_id: Identifier of the question answered.
        selected_option: The option letter the student selected.
    """

    question_id: int
    selected_option: str


@dataclass(frozen=True, slots=True)
class QuizAttemptResult:
    """Normalized outcome of evaluating a completed quiz attempt.

    Attributes:
        day: The course day the attempt was for.
        student_name: Name of the student who attempted the quiz.
        roll_number: Roll/ID number of the student.
        score: Number of questions answered correctly.
        total_questions: Total number of questions in the quiz.
        passed: Whether ``score`` met the passing threshold.
        is_new_best: Whether this attempt improved on the student's
            previous best score.
        previous_best_score: The student's best score prior to this
            attempt, if any.
        per_question_results: Per-question correctness, in question
            order.
    """

    day: int
    student_name: str
    roll_number: str
    score: int
    total_questions: int
    passed: bool
    is_new_best: bool
    previous_best_score: Optional[int]
    per_question_results: tuple[bool, ...]


@dataclass(frozen=True, slots=True)
class LeaderboardEntry:
    """A single normalized leaderboard row.

    Attributes:
        rank: 1-indexed rank within the leaderboard.
        student_name: Name of the student.
        roll_number: Roll/ID number of the student.
        best_score: The student's best recorded score.
        passed: Whether ``best_score`` met the passing threshold.
    """

    rank: int
    student_name: str
    roll_number: str
    best_score: int
    passed: bool


@dataclass(frozen=True, slots=True)
class QuizExportResult:
    """Normalized outcome of exporting quiz results to CSV.

    Attributes:
        export_path: Filesystem path of the written CSV file.
        row_count: Number of student result rows written.
        day: The course day the export was scoped to, or ``None`` if
            the export covered every day.
    """

    export_path: str
    row_count: int
    day: Optional[int] = None


GatewayConfig = dict[str, Any]
"""Loosely-typed bag of construction-time configuration for a gateway.

Kept intentionally permissive: each concrete gateway defines and
validates the specific keys it requires (see each gateway's
``initialize``); the factory is the only place that has to know what
those keys are per gateway type.
"""
