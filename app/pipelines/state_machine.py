"""Generic pipeline state machine.

``PipelineStateMachine`` enforces valid state transitions, tracks which
states have already completed (for idempotent resume), and decides
retry/rollback eligibility. It knows nothing about videos, quizzes,
transcription, or any other domain concept — it operates purely on
:class:`~app.pipelines.states.PipelineState` values, exactly as
required by the architecture brief ("The state machine must NOT know
anything about videos").

This module encodes the transition graph used by the concrete video
pipeline: a linear chain from ``UPLOADED`` through ``READY_FOR_QUERY``,
then sequential quiz and flashcard generation, followed by
``COMPLETED``. ``FAILED`` and ``CANCELLED`` remain reachable from any
non-terminal state.
"""

from __future__ import annotations

from app.pipelines.exceptions import PipelineStateError
from app.pipelines.states import PipelineState

# The forward-progress transition graph mirrors VideoPipeline.execute:
# quiz and flashcard generation run sequentially. FAILED and CANCELLED
# are handled generically in can_transition.
_FORWARD_TRANSITIONS: dict[PipelineState, frozenset[PipelineState]] = {
    PipelineState.UPLOADED: frozenset({PipelineState.TRANSCRIBING}),
    PipelineState.TRANSCRIBING: frozenset({PipelineState.CHUNKING}),
    PipelineState.CHUNKING: frozenset({PipelineState.EMBEDDING}),
    PipelineState.EMBEDDING: frozenset({PipelineState.INDEXING}),
    PipelineState.INDEXING: frozenset({PipelineState.READY_FOR_QUERY}),
    PipelineState.READY_FOR_QUERY: frozenset({PipelineState.GENERATING_QUIZ}),
    PipelineState.GENERATING_QUIZ: frozenset({PipelineState.GENERATING_FLASHCARDS}),
    PipelineState.GENERATING_FLASHCARDS: frozenset({PipelineState.COMPLETED}),
}


class PipelineStateMachine:
    """Tracks and validates the state of a single pipeline execution.

    Attributes:
        current_state: The state the machine currently occupies.
    """

    def __init__(self, initial_state: PipelineState = PipelineState.UPLOADED) -> None:
        """Initialize the machine at a starting state.

        Args:
            initial_state: The state to start in. Defaults to
                ``PipelineState.UPLOADED``. Pass a non-default value
                when reconstructing a machine from a checkpoint.
        """
        self.current_state = initial_state
        self._completed_states: list[PipelineState] = []

    @property
    def completed_states(self) -> tuple[PipelineState, ...]:
        """States this machine has successfully completed, in order.

        Returns:
            An ordered, immutable snapshot of completed states.
        """
        return tuple(self._completed_states)

    @property
    def is_terminal(self) -> bool:
        """Whether the machine is in a terminal state.

        Returns:
            ``True`` if ``current_state.is_terminal`` is ``True``.
        """
        return self.current_state.is_terminal

    def can_transition(self, target: PipelineState) -> bool:
        """Check whether moving to ``target`` is valid from the current state.

        Args:
            target: The state to check.

        Returns:
            ``True`` if the transition is valid. Terminal states have
            no valid outgoing transitions. Any non-terminal state may
            transition to ``FAILED`` or ``CANCELLED``. Otherwise, the
            transition must appear in the forward-progress graph.
        """
        if self.current_state.is_terminal:
            return False
        if target in (PipelineState.FAILED, PipelineState.CANCELLED):
            return True
        return target in _FORWARD_TRANSITIONS.get(self.current_state, frozenset())

    def transition(self, target: PipelineState) -> None:
        """Move the machine to ``target``, recording the prior state as completed.

        Args:
            target: The state to move to.

        Raises:
            PipelineStateError: If the transition is not valid from
                the current state.
        """
        if not self.can_transition(target):
            raise PipelineStateError(
                f"Invalid transition: '{self.current_state.value}' -> "
                f"'{target.value}'."
            )
        if (
            not self.current_state.is_terminal
            and self.current_state not in self._completed_states
            and target not in (PipelineState.FAILED, PipelineState.CANCELLED)
        ):
            self._completed_states.append(self.current_state)
        self.current_state = target

    def is_retryable(self) -> bool:
        """Whether the current state is eligible for a retry attempt.

        Returns:
            ``True`` if the current state is ``FAILED`` — retrying
            means re-attempting the stage that failed, not the
            ``FAILED`` state itself. Terminal states other than
            ``FAILED`` (``COMPLETED``, ``CANCELLED``) are never
            retryable.
        """
        return self.current_state is PipelineState.FAILED

    def is_rollback_eligible(self) -> bool:
        """Whether the machine has any completed stages that could be rolled back.

        Returns:
            ``True`` if at least one state has been recorded as
            completed.
        """
        return len(self._completed_states) > 0

    def restore(
        self,
        current_state: PipelineState,
        completed_states: tuple[PipelineState, ...],
    ) -> None:
        """Reconstruct machine state from a checkpoint.

        Args:
            current_state: The state to resume at.
            completed_states: States already completed prior to this
                checkpoint, in completion order.
        """
        self.current_state = current_state
        self._completed_states = list(completed_states)
