"""Pipeline state vocabulary.

Defines :class:`PipelineState`, the set of states a pipeline execution
can occupy. The concrete video pipeline executes study-material stages
sequentially (quiz, then flashcards). This enum is deliberately more granular than
``app.config.constants.PipelineStage`` (used elsewhere for the
video-level ``pipeline_status`` column described in the architecture
specification): it adds ``CHUNKING`` and ``EMBEDDING`` as distinct,
independently-retryable stages, and adds ``CANCELLED`` as an
operator-triggered terminal state.

Migration note:
    When the Service Layer wraps the legacy AI modules, each stage
    below corresponds to a future service call:
    ``TRANSCRIBING`` → ``TranscriptionService`` (wraps ``translate.py``),
    ``CHUNKING``/``EMBEDDING`` → ``EmbeddingService`` (wraps
    ``embeddings.py``), ``READY_FOR_QUERY`` marks content queryable via
    ``RAGService`` (wraps ``retrieval.py``), and the parallel
    ``GENERATING_QUIZ`` / ``GENERATING_FLASHCARDS`` branches correspond
    to ``QuizService`` (wraps ``quiz_generator.py``) and
    ``FlashcardService`` (wraps ``flashcard_generator.py``). None of
    that wrapping happens in this phase — this module defines the
    vocabulary those future services will orchestrate against.
"""

from __future__ import annotations

from enum import Enum


class PipelineState(str, Enum):
    """A single state in a pipeline execution's lifecycle.

    States progress linearly from ``UPLOADED`` through
    ``READY_FOR_QUERY``, then through quiz and flashcard generation
    before ``COMPLETED``. ``FAILED`` and ``CANCELLED`` are reachable
    from any non-terminal state.
    """

    UPLOADED = "uploaded"
    TRANSCRIBING = "transcribing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    READY_FOR_QUERY = "ready_for_query"
    GENERATING_QUIZ = "generating_quiz"
    GENERATING_FLASHCARDS = "generating_flashcards"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        """Whether this state ends a pipeline execution.

        Returns:
            ``True`` for ``COMPLETED``, ``FAILED``, and ``CANCELLED``;
            ``False`` for every in-progress state.
        """
        return self in (
            PipelineState.COMPLETED,
            PipelineState.FAILED,
            PipelineState.CANCELLED,
        )

    @property
    def is_parallel_branch(self) -> bool:
        """Whether this state is one of the two parallel post-index branches.

        Returns:
            ``True`` for ``GENERATING_QUIZ`` and
            ``GENERATING_FLASHCARDS``.
        """
        return self in (
            PipelineState.GENERATING_QUIZ,
            PipelineState.GENERATING_FLASHCARDS,
        )
