"""Shared type definitions for the pipeline orchestration layer.

This module defines the vocabulary shared between
:mod:`app.pipelines.base`, :mod:`app.pipelines.state_machine`,
:mod:`app.pipelines.execution`, the registry, the factory, and the
manager. It contains data shapes only — no AI logic, no storage, no
database access, and no knowledge of any specific domain (video,
quiz, flashcard, etc.).

All dataclasses are immutable (``frozen=True``) so that a
``PipelineResult`` or ``Checkpoint`` handed to calling code cannot be
mutated out from under the pipeline that produced it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from app.pipelines.states import PipelineState


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


__all__ = [
    "PipelineType",
    "RetryPolicy",
    "Checkpoint",
    "PipelineStageResult",
    "PipelineProgress",
    "PipelineResult",
    "PipelineHealthStatus",
    "PipelineHealth",
    "PipelineEventType",
    "PipelineEvent",
]


class PipelineType(str, Enum):
    """Identifies which pipeline implementation a request refers to.

    Only one pipeline type exists at the time this layer is
    introduced. It is defined as an enum (rather than a bare string)
    so that :mod:`app.pipelines.registry` has a closed, typed set of
    keys to map against, and so that adding a second pipeline type
    later is a one-line addition rather than a new pattern.

    Migration note:
        ``VIDEO_PROCESSING`` is the pipeline type the Service Layer
        will eventually register a concrete pipeline implementation
        for for — the one orchestrating
        ``TranscriptionService`` → ``EmbeddingService`` →
        ``RAGService``/``QuizService``/``FlashcardService``. No such
        implementation is registered by this phase.
    """

    VIDEO_PROCESSING = "video_processing"


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Configuration governing whether and how a failed stage is retried.

    Attributes:
        max_attempts: Maximum number of attempts for a single stage,
            including the first (non-retry) attempt.
        initial_backoff_seconds: Delay before the first retry.
        backoff_multiplier: Factor the backoff delay is multiplied by
            after each retry (exponential backoff).
        max_backoff_seconds: Upper bound on the backoff delay,
            regardless of how many retries have occurred.
    """

    max_attempts: int = 3
    initial_backoff_seconds: float = 1.0
    backoff_multiplier: float = 2.0
    max_backoff_seconds: float = 60.0

    def backoff_for_attempt(self, attempt: int) -> float:
        """Compute the backoff delay before a given retry attempt.

        Args:
            attempt: The 1-indexed retry attempt number (``1`` is the
                first retry, i.e. the second overall attempt).

        Returns:
            The number of seconds to wait before making this attempt,
            capped at ``max_backoff_seconds``.
        """
        delay = self.initial_backoff_seconds * (self.backoff_multiplier ** (attempt - 1))
        return min(delay, self.max_backoff_seconds)


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """A resumable snapshot of a pipeline execution.

    Attributes:
        pipeline_id: Identifier of the pipeline execution this
            checkpoint belongs to.
        state: The last successfully completed (or currently
            in-progress) state at the time the checkpoint was taken.
        completed_states: Every state successfully completed so far,
            in completion order. Used to skip already-finished stages
            on resume, mirroring the "safe retry" pattern described in
            the architecture specification.
        stage_data: Opaque, stage-produced data needed to resume (e.g.
            artifact locations). The pipeline layer stores and returns
            this unchanged — it never inspects or interprets it, since
            doing so would be business logic.
        created_at: When this checkpoint was captured.
    """

    pipeline_id: str
    state: PipelineState
    completed_states: tuple[PipelineState, ...] = field(default_factory=tuple)
    stage_data: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True, slots=True)
class PipelineStageResult:
    """Outcome of executing a single pipeline stage once.

    Attributes:
        state: The state/stage that was executed.
        success: Whether the stage completed without error.
        attempt: The 1-indexed attempt number this result corresponds
            to.
        started_at: When this attempt began.
        completed_at: When this attempt ended, whether it succeeded or
            failed.
        error_message: Human-readable failure summary, present only
            when ``success`` is ``False``.
    """

    state: PipelineState
    success: bool
    attempt: int
    started_at: datetime
    completed_at: datetime
    error_message: Optional[str] = None


@dataclass(frozen=True, slots=True)
class PipelineProgress:
    """A point-in-time snapshot of how far a pipeline execution has gotten.

    Attributes:
        pipeline_id: Identifier of the pipeline execution.
        current_state: The state currently executing (or last reached).
        completed_states: Every state successfully completed so far.
        percent_complete: Rough completion estimate in the range
            ``[0.0, 100.0]``, derived from state count only — this is a
            coordination signal, not a business metric.
        updated_at: When this snapshot was produced.
    """

    pipeline_id: str
    current_state: PipelineState
    completed_states: tuple[PipelineState, ...]
    percent_complete: float
    updated_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True, slots=True)
class PipelineResult:
    """Final outcome of a pipeline execution.

    Attributes:
        pipeline_id: Identifier of the pipeline execution.
        pipeline_type: Which pipeline implementation produced this
            result.
        final_state: The terminal state the pipeline ended in
            (``COMPLETED``, ``FAILED``, or ``CANCELLED``).
        success: Whether ``final_state`` is ``COMPLETED``.
        stage_results: Every stage attempt made during this execution,
            in chronological order.
        started_at: When the pipeline execution began.
        completed_at: When the pipeline execution reached a terminal
            state.
        error_message: Human-readable failure summary, present only
            when ``success`` is ``False``.
    """

    pipeline_id: str
    pipeline_type: PipelineType
    final_state: PipelineState
    success: bool
    stage_results: tuple[PipelineStageResult, ...]
    started_at: datetime
    completed_at: datetime
    error_message: Optional[str] = None


class PipelineHealthStatus(str, Enum):
    """Coarse-grained health state of a pipeline implementation."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class PipelineHealth:
    """Result of a pipeline health check.

    Attributes:
        status: The coarse-grained health state.
        pipeline_type: Which pipeline implementation was checked.
        detail: Optional human-readable detail (e.g. an error summary).
    """

    status: PipelineHealthStatus
    pipeline_type: PipelineType
    detail: Optional[str] = None


class PipelineEventType(str, Enum):
    """Kind of lifecycle event a pipeline execution can emit."""

    STATE_TRANSITION = "state_transition"
    STAGE_STARTED = "stage_started"
    STAGE_COMPLETED = "stage_completed"
    STAGE_FAILED = "stage_failed"
    RETRY_SCHEDULED = "retry_scheduled"
    CHECKPOINT_SAVED = "checkpoint_saved"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class PipelineEvent:
    """A single observable event emitted during a pipeline execution.

    Events are the mechanism by which progress is exposed to callers
    (e.g. for polling or streaming a ``/status/{video_id}``-style
    endpoint in a later phase) without the pipeline layer knowing
    anything about HTTP or persistence.

    Attributes:
        pipeline_id: Identifier of the pipeline execution.
        event_type: The kind of event.
        from_state: State transitioned out of, when applicable.
        to_state: State transitioned into, when applicable.
        timestamp: When the event occurred.
        detail: Optional human-readable detail.
    """

    pipeline_id: str
    event_type: PipelineEventType
    from_state: Optional[PipelineState]
    to_state: Optional[PipelineState]
    timestamp: datetime = field(default_factory=_utc_now)
    detail: Optional[str] = None
