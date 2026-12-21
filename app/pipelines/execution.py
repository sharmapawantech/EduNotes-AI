"""Lightweight pipeline execution engine.

``ExecutionEngine`` is the generic coordinator that runs a single stage
function, times it, retries it according to a
:class:`~app.pipelines.types.RetryPolicy`, records the outcome, and
emits :class:`~app.pipelines.types.PipelineEvent` values. It contains
no AI code, no service calls, and no storage access — it only ever
invokes the async callable it is handed for a given stage and reports
what happened.

Concrete pipelines (a future ``VideoPipeline``, for example) use
``ExecutionEngine`` internally to run each stage; they own *what*
happens in a stage (which service to call), while ``ExecutionEngine``
owns *how* a stage attempt is timed, retried, and recorded.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from app.pipelines.exceptions import PipelineCancellationError, PipelineRetryError
from app.pipelines.state_machine import PipelineStateMachine
from app.pipelines.states import PipelineState
from app.pipelines.types import (
    PipelineEvent,
    PipelineEventType,
    PipelineProgress,
    PipelineStageResult,
    RetryPolicy,
)

def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


StageFn = Callable[[], Awaitable[None]]
"""A single stage's unit of work: an argument-less async callable that
either completes normally or raises. What it does internally (call a
service, nothing else) is entirely up to the caller of
:meth:`ExecutionEngine.run_stage` — the engine never inspects it."""



_FORWARD_PROGRESS_STATES = (
    PipelineState.UPLOADED,
    PipelineState.TRANSCRIBING,
    PipelineState.CHUNKING,
    PipelineState.EMBEDDING,
    PipelineState.INDEXING,
    PipelineState.READY_FOR_QUERY,
    PipelineState.GENERATING_QUIZ,
    PipelineState.GENERATING_FLASHCARDS,
)


def build_pipeline_progress(
    pipeline_id: str,
    state_machine: PipelineStateMachine,
) -> PipelineProgress:
    """Build a bounded progress snapshot from completed forward states.

    A successful terminal state is always 100%. Failed and cancelled
    executions never report completion, even if they stop near the end.
    """
    current = state_machine.current_state
    if current is PipelineState.COMPLETED:
        percent = 100.0
    else:
        completed = set(state_machine.completed_states)
        completed_count = sum(1 for state in _FORWARD_PROGRESS_STATES if state in completed)
        percent = round(min(99.0, max(0.0, completed_count / len(_FORWARD_PROGRESS_STATES) * 100.0)), 1)

    return PipelineProgress(
        pipeline_id=pipeline_id,
        current_state=current,
        completed_states=state_machine.completed_states,
        percent_complete=percent,
    )


class ExecutionEngine:
    """Runs individual pipeline stages with retry, timing, and event tracking.

    Attributes:
        pipeline_id: Identifier of the pipeline execution this engine
            instance is coordinating.
        retry_policy: Retry policy applied to every stage run through
            this engine.
    """

    def __init__(self, *, pipeline_id: str, retry_policy: RetryPolicy) -> None:
        """Initialize the engine for a single pipeline execution.

        Args:
            pipeline_id: Identifier of the pipeline execution.
            retry_policy: Retry policy to apply to stage failures.
        """
        self.pipeline_id = pipeline_id
        self.retry_policy = retry_policy
        self._events: list[PipelineEvent] = []
        self._stage_results: list[PipelineStageResult] = []
        self._cancelled = False

    @property
    def events(self) -> tuple[PipelineEvent, ...]:
        """Every event emitted by this engine so far, in order.

        Returns:
            An ordered, immutable snapshot of emitted events.
        """
        return tuple(self._events)

    @property
    def stage_results(self) -> tuple[PipelineStageResult, ...]:
        """Every stage attempt recorded by this engine so far, in order.

        Returns:
            An ordered, immutable snapshot of stage results.
        """
        return tuple(self._stage_results)

    async def run_stage(self, state: PipelineState, stage_fn: StageFn) -> PipelineStageResult:
        """Execute one stage, retrying on failure per ``retry_policy``.

        Args:
            state: The pipeline state this stage corresponds to, used
                only for labeling events and results.
            stage_fn: The unit of work to execute. Receives no
                arguments and returns nothing; a raised exception is
                treated as stage failure.

        Returns:
            The result of the final attempt (successful, or the last
            failure once retries are exhausted).

        Raises:
            PipelineCancellationError: If :meth:`cancel` was called
                before this stage started.
        """
        if self._cancelled:
            raise PipelineCancellationError(
                f"Cannot run stage '{state.value}': execution was cancelled.",
                pipeline_id=self.pipeline_id,
            )

        self._emit(PipelineEventType.STAGE_STARTED, to_state=state)

        last_result: PipelineStageResult | None = None
        for attempt in range(1, self.retry_policy.max_attempts + 1):
            if self._cancelled:
                raise PipelineCancellationError(
                    f"Cancelled while running stage '{state.value}'.",
                    pipeline_id=self.pipeline_id,
                )

            started_at = _utc_now()
            try:
                await stage_fn()
            except Exception as exc:  # noqa: BLE001 - stage errors are opaque here
                completed_at = _utc_now()
                last_result = PipelineStageResult(
                    state=state,
                    success=False,
                    attempt=attempt,
                    started_at=started_at,
                    completed_at=completed_at,
                    error_message=str(exc),
                )
                self._stage_results.append(last_result)
                self._emit(
                    PipelineEventType.STAGE_FAILED,
                    to_state=state,
                    detail=str(exc),
                )
                if attempt < self.retry_policy.max_attempts:
                    delay = self.retry_policy.backoff_for_attempt(attempt)
                    self._emit(
                        PipelineEventType.RETRY_SCHEDULED,
                        to_state=state,
                        detail=f"attempt {attempt + 1} in {delay:.1f}s",
                    )
                    await asyncio.sleep(delay)
                    continue
                raise PipelineRetryError(
                    f"Stage '{state.value}' failed after "
                    f"{self.retry_policy.max_attempts} attempt(s).",
                    pipeline_id=self.pipeline_id,
                ) from exc
            else:
                completed_at = _utc_now()
                last_result = PipelineStageResult(
                    state=state,
                    success=True,
                    attempt=attempt,
                    started_at=started_at,
                    completed_at=completed_at,
                )
                self._stage_results.append(last_result)
                self._emit(PipelineEventType.STAGE_COMPLETED, to_state=state)
                return last_result

        # Unreachable: the loop above always returns or raises.
        assert last_result is not None
        return last_result

    def cancel(self) -> None:
        """Mark this execution as cancelled.

        Any stage currently awaited via :meth:`run_stage` will observe
        cancellation at its next checkpoint (before starting or before
        each attempt) and raise
        :class:`~app.pipelines.exceptions.PipelineCancellationError`.
        """
        self._cancelled = True
        self._emit(PipelineEventType.CANCELLED, to_state=PipelineState.CANCELLED)

    def get_progress(self, state_machine: PipelineStateMachine) -> PipelineProgress:
        """Build a progress snapshot from a state machine's current position.

        Args:
            state_machine: The state machine tracking this execution's
                position.

        Returns:
            A snapshot combining the state machine's position with
            this engine's recorded stage attempts.
        """
        return build_pipeline_progress(self.pipeline_id, state_machine)

    def _emit(
        self,
        event_type: PipelineEventType,
        *,
        from_state: PipelineState | None = None,
        to_state: PipelineState | None = None,
        detail: str | None = None,
    ) -> None:
        """Record a pipeline event.

        Args:
            event_type: The kind of event.
            from_state: State transitioned out of, when applicable.
            to_state: State transitioned into, when applicable.
            detail: Optional human-readable detail.
        """
        self._events.append(
            PipelineEvent(
                pipeline_id=self.pipeline_id,
                event_type=event_type,
                from_state=from_state,
                to_state=to_state,
                detail=detail,
            )
        )
