"""Abstract base pipeline interface.

``BasePipeline`` defines the contract every pipeline implementation
must satisfy. It contains **interfaces only** — no AI calls, no
storage I/O, no database access, and no domain logic. A future
``VideoPipeline`` (built in the Service Layer phase, wrapping
``TranscriptionService``, ``EmbeddingService``, ``RAGService``,
``QuizService``, and ``FlashcardService``) will subclass this and
implement each method by calling those services in the order dictated
by :mod:`app.pipelines.state_machine`.

Mirrors ``app.providers.base.BaseProvider`` and
``app.storage.base.BaseStorage`` in structure: the only non-abstract
behavior here is bookkeeping (storing configuration, owning a
:class:`~app.pipelines.state_machine.PipelineStateMachine`, tracking
whether ``initialize`` has run) so it is not re-implemented, and
therefore re-diverged, in every concrete pipeline.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.pipelines.context import PipelineContext
from app.pipelines.state_machine import PipelineStateMachine
from app.pipelines.states import PipelineState
from app.pipelines.types import (
    Checkpoint,
    PipelineHealth,
    PipelineResult,
    RetryPolicy,
)


class BasePipeline(ABC):
    """Contract that every pipeline implementation must satisfy.

    Attributes:
        context: The identifying context this pipeline instance was
            constructed for.
        retry_policy: The retry policy governing stage retries for
            this pipeline instance.
    """

    def __init__(
        self,
        *,
        context: PipelineContext,
        retry_policy: RetryPolicy,
    ) -> None:
        """Store the configuration this pipeline instance was created with.

        Concrete subclasses must not perform any service calls,
        storage access, or database access here — that belongs in
        :meth:`execute` (and, transitively, the services it invokes).

        Args:
            context: Identifying context for this execution.
            retry_policy: Retry policy to apply to failed stages.
        """
        self.context = context
        self.retry_policy = retry_policy
        self._state_machine = PipelineStateMachine()
        self._initialized = False

    @property
    def is_initialized(self) -> bool:
        """Whether :meth:`initialize` has completed successfully.

        Returns:
            ``True`` once the pipeline is ready to execute.
        """
        return self._initialized

    @property
    def current_state(self) -> PipelineState:
        """The state this pipeline execution currently occupies.

        Returns:
            The current :class:`~app.pipelines.states.PipelineState`.
        """
        return self._state_machine.current_state

    @abstractmethod
    async def initialize(self) -> None:
        """Prepare the pipeline for use.

        Implementations perform any per-execution setup here (e.g.
        acquiring references to the services this pipeline will
        coordinate), and are expected to set
        ``self._initialized = True`` upon success. Must not itself run
        any stage.
        """
        raise NotImplementedError

    @abstractmethod
    async def validate(self) -> None:
        """Validate that this pipeline's context is complete and consistent.

        Implementations check preconditions (e.g. required context
        fields are present) before :meth:`execute` is called. This is
        structural validation only — it must not perform business
        validation that belongs to a service.

        Raises:
            PipelineValidationError: If validation fails.
        """
        raise NotImplementedError

    @abstractmethod
    async def execute(self) -> PipelineResult:
        """Run the pipeline from its current state through to completion.

        Implementations advance :attr:`_state_machine` one state at a
        time, invoking the appropriate service for each stage,
        recording a :class:`~app.pipelines.types.PipelineStageResult`
        per attempt, and stopping at the first terminal state reached.

        Returns:
            The final outcome of the execution.
        """
        raise NotImplementedError

    @abstractmethod
    async def resume(self, checkpoint: Checkpoint) -> PipelineResult:
        """Resume execution from a previously saved checkpoint.

        Implementations restore :attr:`_state_machine` from
        ``checkpoint`` and continue execution, skipping any state
        already present in ``checkpoint.completed_states``.

        Args:
            checkpoint: The checkpoint to resume from.

        Returns:
            The final outcome of the resumed execution.
        """
        raise NotImplementedError

    @abstractmethod
    async def rollback(self) -> None:
        """Undo the effects of the most recently completed stage, if possible.

        Whether rollback is meaningful depends on the concrete
        pipeline and the services it wraps — this layer only defines
        the contract that such an operation exists.
        """
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> PipelineHealth:
        """Check whether this pipeline is currently able to execute.

        Returns:
            The pipeline's current health status.
        """
        raise NotImplementedError

    @abstractmethod
    async def shutdown(self) -> None:
        """Release any resources held by the pipeline.

        Implementations are expected to set ``self._initialized =
        False`` upon completion.
        """
        raise NotImplementedError

    def __repr__(self) -> str:
        """Return a debug-friendly representation of this pipeline instance.

        Returns:
            A string identifying the pipeline type, id, and current
            state.
        """
        return (
            f"{self.__class__.__name__}("
            f"pipeline_id={self.context.pipeline_id!r}, "
            f"pipeline_type={self.context.pipeline_type!r}, "
            f"state={self.current_state!r}, "
            f"initialized={self._initialized})"
        )
