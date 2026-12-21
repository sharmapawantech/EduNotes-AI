"""Centralized registry mapping service names to service classes.

This is the single place in the codebase where a canonical service
name (e.g. ``"video"``) is associated with the concrete
:class:`~app.services.base.BaseService` subclass that implements it.
Mirrors ``app.gateways.registry`` and ``app.pipelines.registry``.

Services self-register: :func:`_register_builtin_services` is called
once, at package import time (see :mod:`app.services.__init__`), so
:func:`get_service_class` resolves correctly without every caller
needing to remember to import each service module first.
"""

from __future__ import annotations

from app.services.base import BaseService
from app.services.exceptions import ConfigurationError, ValidationError

__all__ = [
    "SERVICE_NAMES",
    "register_service",
    "get_service_class",
    "service_exists",
    "list_registered_services",
]

# The closed set of canonical service names this registry accepts.
# Kept as a plain tuple of strings (rather than an ``Enum``) since the
# Service Layer's type vocabulary (``app.services.types``) is
# intentionally scoped to result/status shapes, not a service-identity
# enum — this tuple is this module's equivalent, local to the registry.
SERVICE_NAMES: tuple[str, ...] = (
    "video",
    "transcript",
    "embedding",
    "retrieval",
    "artifact",
    "quiz",
    "flashcard",
    "study_material",
    "review",
    "attempt",
    "course",
    "folder",
    "user",
    "pipeline",
)

_SERVICE_REGISTRY: dict[str, type[BaseService]] = {}


def register_service(
    name: str,
    service_class: type[BaseService],
    *,
    overwrite: bool = False,
) -> None:
    """Register a concrete service implementation under a canonical name.

    Args:
        name: The canonical service name (see :data:`SERVICE_NAMES`).
        service_class: The :class:`~app.services.base.BaseService`
            subclass to register.
        overwrite: Whether to silently replace an existing
            registration for ``name``. Defaults to ``False`` so
            accidental double-registration is caught early.

    Raises:
        ValidationError: If ``name`` is not one of
            :data:`SERVICE_NAMES`, if ``service_class`` is not a
            subclass of :class:`~app.services.base.BaseService`, or if
            ``name`` is already registered and ``overwrite`` is
            ``False``.
    """
    if name not in SERVICE_NAMES:
        raise ValidationError(
            f"'{name}' is not a recognized service name. Expected one "
            f"of {SERVICE_NAMES!r}."
        )
    if not (isinstance(service_class, type) and issubclass(service_class, BaseService)):
        raise ValidationError(
            f"Cannot register '{service_class!r}' for '{name}': it is "
            "not a BaseService subclass."
        )
    if not overwrite and name in _SERVICE_REGISTRY:
        raise ValidationError(
            f"'{name}' is already registered to "
            f"'{_SERVICE_REGISTRY[name].__name__}'. Pass overwrite=True "
            "to replace it intentionally."
        )
    _SERVICE_REGISTRY[name] = service_class


def get_service_class(name: str) -> type[BaseService]:
    """Resolve a canonical service name to its concrete service class.

    Args:
        name: The canonical service name to resolve.

    Returns:
        The :class:`~app.services.base.BaseService` subclass
        registered for ``name``.

    Raises:
        ConfigurationError: If no service class is registered for
            ``name``.
    """
    try:
        return _SERVICE_REGISTRY[name]
    except KeyError as exc:
        raise ConfigurationError(
            f"No service implementation registered for '{name}'.",
            service_name=name,
        ) from exc


def service_exists(name: str) -> bool:
    """Check whether a service implementation is registered under a name.

    Args:
        name: The canonical service name to check.

    Returns:
        ``True`` if a service class is registered for ``name``.
    """
    return name in _SERVICE_REGISTRY


def list_registered_services() -> tuple[str, ...]:
    """List every canonical service name currently registered.

    Returns:
        A tuple of every registered service name.
    """
    return tuple(_SERVICE_REGISTRY.keys())


def _register_builtin_services() -> None:
    """Register the twelve built-in service implementations.

    Imported lazily, inside the function, to avoid a circular import
    between this module and the concrete service modules (each of
    which may import from :mod:`app.services.base` and
    :mod:`app.services.exceptions`, both of which this module also
    depends on).
    """
    from app.services.artifact_service import ArtifactService
    from app.services.attempt_service import AttemptService
    from app.services.course_service import CourseService
    from app.services.folder_service import FolderService
    from app.services.embedding_service import EmbeddingService
    from app.services.flashcard_service import FlashcardService
    from app.services.pipeline_service import PipelineService
    from app.services.quiz_service import QuizService
    from app.services.retrieval_service import RetrievalService
    from app.services.review_service import ReviewService
    from app.services.study_material_service import StudyMaterialService
    from app.services.transcript_service import TranscriptService
    from app.services.user_service import UserService
    from app.services.video_service import VideoService

    for name, service_class in (
        ("video", VideoService),
        ("transcript", TranscriptService),
        ("embedding", EmbeddingService),
        ("retrieval", RetrievalService),
        ("artifact", ArtifactService),
        ("quiz", QuizService),
        ("flashcard", FlashcardService),
        ("study_material", StudyMaterialService),
        ("review", ReviewService),
        ("attempt", AttemptService),
        ("course", CourseService),
        ("folder", FolderService),
        ("user", UserService),
        ("pipeline", PipelineService),
    ):
        if not service_exists(name):
            register_service(name, service_class)
