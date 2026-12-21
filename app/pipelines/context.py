"""Immutable pipeline context objects.

Context objects carry the identifying and execution-tracking state a
pipeline needs to run — they carry data only, never behavior. A
``PipelineContext`` (or a subclass such as ``VideoPipelineContext``) is
handed to a pipeline once, at construction time, and never mutated;
progress is instead tracked through :class:`~app.pipelines.types.PipelineProgress`
snapshots and :class:`~app.pipelines.types.PipelineEvent` emissions.

``VideoPipelineContext`` is the one domain-shaped exception to the
"pipeline layer knows nothing about videos" rule, and it is a narrow
one: it exists only so the future video-processing pipeline
implementation has somewhere to carry a ``video_id`` and
``source_object_key``. It is a plain data holder with no methods
beyond field access — the generic pieces of this layer
(:mod:`app.pipelines.state_machine`, :mod:`app.pipelines.execution`)
depend only on the domain-agnostic ``PipelineContext`` /
``ExecutionContext`` and never import ``VideoPipelineContext``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from app.pipelines.states import PipelineState
from app.pipelines.types import Checkpoint, PipelineType


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


__all__ = ["PipelineContext", "VideoPipelineContext", "ExecutionContext"]


@dataclass(frozen=True, slots=True)
class PipelineContext:
    """Identifying information for a single pipeline execution.

    Attributes:
        pipeline_id: Unique identifier for this execution, used to
            correlate checkpoints, progress snapshots, and events.
        pipeline_type: Which pipeline implementation this execution
            belongs to.
        created_at: When this context was constructed.
        metadata: Arbitrary caller-supplied key/value pairs (e.g.
            correlation IDs) that the pipeline layer stores and passes
            through without interpreting.
    """

    pipeline_id: str
    pipeline_type: PipelineType
    created_at: datetime = field(default_factory=_utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class VideoPipelineContext(PipelineContext):
    """Context for a video-processing pipeline execution.

    This adds only identifiers a future ``VideoPipeline`` needs to
    locate its input and correlate its output — no processing
    parameters, no AI configuration, no business rules.

    Attributes:
        video_id: Identifier of the video record this execution
            processes.
        source_object_key: Storage key of the raw uploaded video, as
            returned by the Storage Layer. The pipeline layer treats
            this as an opaque string; it never touches storage itself.
    """

    video_id: str = ""
    source_object_key: str = ""


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    """Mutable-in-spirit-but-immutable-in-practice execution tracking state.

    Where :class:`PipelineContext` identifies *what* is being run,
    ``ExecutionContext`` captures *where a specific attempt currently
    is*. A new ``ExecutionContext`` is produced (not mutated) each time
    the state machine advances, is retried, or is resumed from a
    checkpoint.

    Attributes:
        pipeline_id: Identifier of the pipeline execution this belongs
            to. Matches the owning :class:`PipelineContext`.
        current_state: The state currently executing or last reached.
        attempt: The 1-indexed attempt number for ``current_state``.
        checkpoint: The most recently saved checkpoint, if any. Present
            when this execution was resumed rather than started fresh.
        started_at: When this attempt began.
    """

    pipeline_id: str
    current_state: PipelineState
    attempt: int = 1
    checkpoint: Optional[Checkpoint] = None
    started_at: datetime = field(default_factory=_utc_now)
