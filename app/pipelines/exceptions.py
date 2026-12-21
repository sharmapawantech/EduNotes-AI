"""Custom exceptions for the pipeline orchestration layer.

Every error raised anywhere inside ``app.pipelines`` must be an
instance of :class:`PipelineError` (or one of its subclasses), so that
calling code can catch orchestration failures with a single,
predictable exception type. Mirrors ``app.providers.exceptions`` and
``app.storage.exceptions`` in structure.
"""

from __future__ import annotations

from typing import Optional


class PipelineError(Exception):
    """Base class for every exception raised by the pipeline layer.

    Attributes:
        message: Human-readable description of the failure.
        pipeline_id: Optional identifier of the pipeline execution
            involved, if known.
    """

    def __init__(self, message: str, *, pipeline_id: Optional[str] = None) -> None:
        """Initialize the exception.

        Args:
            message: Human-readable description of the failure.
            pipeline_id: Optional identifier of the pipeline execution
                involved.
        """
        self.message = message
        self.pipeline_id = pipeline_id
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Build the final exception message, including pipeline context.

        Returns:
            The formatted message string.
        """
        if self.pipeline_id:
            return f"[{self.pipeline_id}] {self.message}"
        return self.message


class PipelineValidationError(PipelineError):
    """Raised when a pipeline or its context fails pre-execution validation.

    Examples include a missing required context field or an
    unsupported ``PipelineType``.
    """


class PipelineExecutionError(PipelineError):
    """Raised when a pipeline stage fails during execution.

    This wraps the underlying failure without inspecting its meaning
    — the pipeline layer coordinates execution, it does not interpret
    domain-specific errors from the stage that was run.
    """


class PipelineStateError(PipelineError):
    """Raised when an invalid state transition is attempted.

    For example, attempting to move from ``COMPLETED`` back to
    ``TRANSCRIBING``, or executing a stage that is not the current
    state's valid successor.
    """


class PipelineRetryError(PipelineError):
    """Raised when a stage cannot be retried.

    This covers exhausting ``RetryPolicy.max_attempts`` and attempting
    to retry a stage that is not in a retryable state (e.g. a
    terminal state).
    """


class PipelineCheckpointError(PipelineError):
    """Raised when saving or restoring a :class:`~app.pipelines.types.Checkpoint` fails.

    This covers a missing checkpoint on resume, or a checkpoint whose
    recorded state is incompatible with the pipeline attempting to
    resume from it.
    """


class PipelineCancellationError(PipelineError):
    """Raised when a pipeline cannot be cancelled.

    For example, attempting to cancel a pipeline that has already
    reached a terminal state.
    """
