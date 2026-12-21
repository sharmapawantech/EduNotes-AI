"""Pipeline orchestration layer.

This package coordinates *when* and *in what order* work happens
across a video's processing lifecycle. It performs no AI logic, no
storage I/O, and no database access itself — it exists so that a
future Service Layer (``TranscriptionService``, ``EmbeddingService``,
``RAGService``, ``QuizService``, ``FlashcardService``, each wrapping
the corresponding legacy module from the AI project) has somewhere to
plug in, with retry, checkpointing, and resumability already solved.

Typical usage (once a concrete pipeline is registered in a later
phase):
    >>> from app.pipelines import get_pipeline_manager, VideoPipelineContext, PipelineType
    >>> context = VideoPipelineContext(
    ...     pipeline_id="pipe_123",
    ...     pipeline_type=PipelineType.VIDEO_PROCESSING,
    ...     video_id="vid_456",
    ...     source_object_key="videos/day-01/lecture.mp4",
    ... )
    >>> manager = await get_pipeline_manager()
    >>> result = await manager.start_pipeline(context)

No concrete pipeline is registered by this phase — calling the above
before the Service Layer registers a ``VideoPipeline`` (via
:func:`app.pipelines.registry.register_pipeline`) raises
:class:`~app.pipelines.exceptions.PipelineValidationError`, by design.
"""

from app.pipelines.base import BasePipeline
from app.pipelines.context import ExecutionContext, PipelineContext, VideoPipelineContext
from app.pipelines.exceptions import (
    PipelineCancellationError,
    PipelineCheckpointError,
    PipelineError,
    PipelineExecutionError,
    PipelineRetryError,
    PipelineStateError,
    PipelineValidationError,
)
from app.pipelines.execution import ExecutionEngine
from app.pipelines.factory import create_pipeline
from app.pipelines.manager import PipelineManager, get_pipeline_manager
from app.pipelines.registry import (
    get_pipeline_class,
    list_registered_pipeline_types,
    register_pipeline,
)
from app.pipelines.state_machine import PipelineStateMachine
from app.pipelines.states import PipelineState
from app.pipelines.types import (
    Checkpoint,
    PipelineEvent,
    PipelineEventType,
    PipelineHealth,
    PipelineHealthStatus,
    PipelineProgress,
    PipelineResult,
    PipelineStageResult,
    PipelineType,
    RetryPolicy,
)

__all__ = [
    "BasePipeline",
    "PipelineManager",
    "get_pipeline_manager",
    "create_pipeline",
    "get_pipeline_class",
    "register_pipeline",
    "list_registered_pipeline_types",
    "PipelineStateMachine",
    "ExecutionEngine",
    "PipelineContext",
    "VideoPipelineContext",
    "ExecutionContext",
    "PipelineState",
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
    "PipelineError",
    "PipelineValidationError",
    "PipelineExecutionError",
    "PipelineStateError",
    "PipelineRetryError",
    "PipelineCheckpointError",
    "PipelineCancellationError",
]
