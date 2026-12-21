"""Dependency-injecting factory for the Business Service Layer.

``create_service`` is the only supported way to construct a concrete
service. It resolves exactly the collaborators a given service needs
(a database session factory, the gateway manager, the storage
backend, the pipeline manager) from their respective owning managers,
then passes them into that service's constructor. It never constructs
a business object (a ``Video``, a ``Quiz``, ...) itself — only service
instances.
"""

from __future__ import annotations

from typing import Awaitable, Callable, Optional

from app.config import Settings
from app.database import SessionFactory, get_database_manager
from app.gateways import GatewayManager, get_gateway_manager
from app.services.base import BaseService
from app.services.exceptions import ConfigurationError
from app.services.registry import get_service_class
from app.storage import BaseStorage, StorageManager

__all__ = ["create_service"]

_Builder = Callable[[Optional[Settings]], Awaitable[BaseService]]


async def _session_factory(settings: Optional[Settings]) -> SessionFactory:
    """Resolve the shared database session factory.

    Args:
        settings: Unused; the database connection is configured from
            :func:`app.config.get_settings` by the Database Layer
            itself. Accepted for a uniform builder signature.

    Returns:
        The process-wide :class:`~app.database.session.SessionFactory`.
    """
    manager = await get_database_manager()
    return await manager.get_session_factory()


async def _gateway_manager(settings: Optional[Settings]) -> GatewayManager:
    """Resolve the shared gateway manager.

    Args:
        settings: Unused; accepted for a uniform builder signature.

    Returns:
        The process-wide :class:`~app.gateways.manager.GatewayManager`.
    """
    return await get_gateway_manager()


async def _storage(settings: Optional[Settings]) -> BaseStorage:
    """Resolve the active storage backend.

    Args:
        settings: Forwarded to
            :meth:`~app.storage.manager.StorageManager.get_storage` so
            a caller-supplied settings override is honored.

    Returns:
        The process-wide, initialized :class:`~app.storage.base.BaseStorage`.
    """
    return await StorageManager.get_storage(settings)


async def _pipeline_manager(settings: Optional[Settings]) -> "PipelineManager":
    """Resolve the shared pipeline manager.

    Args:
        settings: Unused; accepted for a uniform builder signature.

    Returns:
        The process-wide :class:`~app.pipelines.manager.PipelineManager`.
    """
    from app.pipelines import get_pipeline_manager
    return await get_pipeline_manager()


async def _build_video_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``VideoService`` with its required collaborators."""
    from app.services.video_service import VideoService
    from app.pipelines import PipelineManager

    return VideoService(
        session_factory=await _session_factory(settings),
        storage=await _storage(settings),
        pipeline_manager=await _pipeline_manager(settings),  # type: ignore[arg-type]
        settings=settings,
    )


async def _build_transcript_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``TranscriptService`` with its required collaborators."""
    from app.services.transcript_service import TranscriptService

    return TranscriptService(
        session_factory=await _session_factory(settings),
        gateway_manager=await _gateway_manager(settings),
        settings=settings,
    )


async def _build_embedding_service(settings: Optional[Settings]) -> BaseService:
    """Construct an ``EmbeddingService`` with its required collaborators."""
    from app.services.embedding_service import EmbeddingService

    return EmbeddingService(
        gateway_manager=await _gateway_manager(settings),
        settings=settings,
    )


async def _build_retrieval_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``RetrievalService`` with its required collaborators."""
    from app.services.retrieval_service import RetrievalService

    return RetrievalService(
        gateway_manager=await _gateway_manager(settings),
        session_factory=await _session_factory(settings),
        settings=settings,
    )


async def _build_artifact_service(settings: Optional[Settings]) -> BaseService:
    """Construct an ``ArtifactService`` with its required collaborators."""
    from app.services.artifact_service import ArtifactService

    return ArtifactService(
        session_factory=await _session_factory(settings),
        storage=await _storage(settings),
        settings=settings,
    )


async def _build_quiz_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``QuizService`` with its required collaborators."""
    from app.services.quiz_service import QuizService

    return QuizService(gateway_manager=await _gateway_manager(settings), settings=settings)


async def _build_flashcard_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``FlashcardService`` with its required collaborators."""
    from app.services.flashcard_service import FlashcardService

    return FlashcardService(gateway_manager=await _gateway_manager(settings), settings=settings)


async def _build_study_material_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``StudyMaterialService`` with its required collaborators."""
    from app.services.manager import get_service_manager
    from app.services.study_material_service import StudyMaterialService

    manager = await get_service_manager()
    return StudyMaterialService(
        session_factory=await _session_factory(settings),
        quiz_service=await manager.get_service("quiz"),
        flashcard_service=await manager.get_service("flashcard"),
        settings=settings,
    )


async def _build_review_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``ReviewService`` with its required collaborators."""
    from app.services.review_service import ReviewService

    return ReviewService(gateway_manager=await _gateway_manager(settings), settings=settings)


async def _build_attempt_service(settings: Optional[Settings]) -> BaseService:
    """Construct an ``AttemptService`` with its required collaborators."""
    from app.services.attempt_service import AttemptService

    return AttemptService(gateway_manager=await _gateway_manager(settings), settings=settings)


async def _build_course_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``CourseService`` with its required collaborators."""
    from app.services.course_service import CourseService

    return CourseService(session_factory=await _session_factory(settings), settings=settings)


async def _build_folder_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``FolderService`` with its required collaborators."""
    from app.services.folder_service import FolderService

    return FolderService(session_factory=await _session_factory(settings), settings=settings)


async def _build_user_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``UserService`` with its required collaborators."""
    from app.services.user_service import UserService

    return UserService(session_factory=await _session_factory(settings), settings=settings)


async def _build_pipeline_service(settings: Optional[Settings]) -> BaseService:
    """Construct a ``PipelineService`` with its required collaborators."""
    from app.services.pipeline_service import PipelineService
    from app.pipelines import PipelineManager

    return PipelineService(pipeline_manager=await _pipeline_manager(settings), settings=settings)  # type: ignore[arg-type]


_BUILDERS: dict[str, _Builder] = {
    "video": _build_video_service,
    "transcript": _build_transcript_service,
    "embedding": _build_embedding_service,
    "retrieval": _build_retrieval_service,
    "artifact": _build_artifact_service,
    "quiz": _build_quiz_service,
    "flashcard": _build_flashcard_service,
    "study_material": _build_study_material_service,
    "review": _build_review_service,
    "attempt": _build_attempt_service,
    "course": _build_course_service,
    "folder": _build_folder_service,
    "user": _build_user_service,
    "pipeline": _build_pipeline_service,
}


async def create_service(name: str, *, settings: Optional[Settings] = None) -> BaseService:
    """Construct a fully dependency-injected service instance.

    The returned instance has not yet had
    :meth:`~app.services.base.BaseService.initialize` awaited; callers
    (normally :class:`~app.services.manager.ServiceManager`) are
    responsible for that.

    Args:
        name: The canonical service name (see
            :data:`app.services.registry.SERVICE_NAMES`).
        settings: Optional settings override forwarded to whichever
            managers this service's construction needs.

    Returns:
        A constructed, not-yet-initialized service instance.

    Raises:
        ConfigurationError: If ``name`` has no registered service
            class, or (defensively) no builder wired for it.
    """
    # Confirms ``name`` is a real, registered service before touching
    # any manager — a cheap check that turns a typo'd name into an
    # immediate, clear error instead of a partially-resolved
    # dependency chain.
    get_service_class(name)

    builder = _BUILDERS.get(name)
    if builder is None:
        raise ConfigurationError(
            f"No factory builder is wired for service '{name}'.",
            service_name=name,
        )
    return await builder(settings)
