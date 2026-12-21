"""Centralized registry mapping pipeline types to pipeline classes.

This is the single place in the codebase where a
:class:`~app.pipelines.types.PipelineType` is associated with the
concrete :class:`~app.pipelines.base.BasePipeline` subclass that
implements it. Mirrors ``app.providers.registry`` and
``app.storage.registry``.

Migration note:
    Unlike the Provider and Storage registries, this registry starts
    **empty**. No concrete pipeline implementation exists yet — that
    is Service Layer work, out of scope for this phase. When the
    Service Layer introduces (for example) a ``VideoPipeline`` that
    wraps ``TranscriptionService``, ``EmbeddingService``,
    ``RAGService``, ``QuizService``, and ``FlashcardService``, it
    registers itself here via :func:`register_pipeline` — this module
    does not need to change.
"""

from __future__ import annotations

from app.pipelines.base import BasePipeline
from app.pipelines.exceptions import PipelineValidationError
from app.pipelines.types import PipelineType

_PIPELINE_REGISTRY: dict[PipelineType, type[BasePipeline]] = {}


def register_pipeline(
    pipeline_type: PipelineType,
    pipeline_class: type[BasePipeline],
) -> None:
    """Register a concrete pipeline implementation for a pipeline type.

    Args:
        pipeline_type: The pipeline type ``pipeline_class`` implements.
        pipeline_class: The :class:`~app.pipelines.base.BasePipeline`
            subclass to register.

    Raises:
        PipelineValidationError: If ``pipeline_class`` is not a
            subclass of :class:`~app.pipelines.base.BasePipeline`.
    """
    if not (isinstance(pipeline_class, type) and issubclass(pipeline_class, BasePipeline)):
        raise PipelineValidationError(
            f"Cannot register '{pipeline_class!r}' for "
            f"'{pipeline_type.value}': it is not a BasePipeline subclass."
        )
    _PIPELINE_REGISTRY[pipeline_type] = pipeline_class


def get_pipeline_class(pipeline_type: PipelineType) -> type[BasePipeline]:
    """Resolve a pipeline type to its concrete pipeline class.

    Args:
        pipeline_type: The pipeline type to resolve.

    Returns:
        The :class:`~app.pipelines.base.BasePipeline` subclass
        registered for ``pipeline_type``.

    Raises:
        PipelineValidationError: If no pipeline class is registered
            for ``pipeline_type`` yet.
    """
    try:
        return _PIPELINE_REGISTRY[pipeline_type]
    except KeyError as exc:
        raise PipelineValidationError(
            f"No pipeline implementation registered for "
            f"'{pipeline_type.value}'. This is expected until the "
            f"Service Layer registers a concrete implementation."
        ) from exc


def list_registered_pipeline_types() -> tuple[PipelineType, ...]:
    """List every pipeline type currently registered.

    Returns:
        A tuple of all registered :class:`PipelineType` values. Empty
        until a later phase registers a concrete implementation.
    """
    return tuple(_PIPELINE_REGISTRY.keys())
