"""Business Service Layer — Phase 2.7B.

This package is the only layer allowed to orchestrate application
workflows. It sits directly on top of the Gateway, Repository,
Storage, and Pipeline layers and coordinates them; it never performs
AI computation, calls an LLM, embeds text, or executes SQL itself.

Dependency direction::

    Routes -> Business Services -> Gateways / Repositories / Storage / Pipelines -> Providers

Every concrete service self-registers under a canonical name (see
:data:`app.services.registry.SERVICE_NAMES`) via
:func:`app.services.registry._register_builtin_services`, called once
below. The Routes layer (a later phase) should depend only on the
public names re-exported here — obtaining services through
:func:`get_service_manager` rather than importing a concrete service
module directly.

Example:
    >>> from app.services import get_service_manager
    >>> manager = await get_service_manager()
    >>> quiz_service = await manager.get_service("quiz")
    >>> result = await quiz_service.generate(day=1)
"""

from __future__ import annotations

from app.services.artifact_service import ArtifactService
from app.services.attempt_service import AttemptService
from app.services.base import BaseService
from app.services.course_service import CourseService, CourseStatistics
from app.services.embedding_service import EmbeddingService
from app.services.exceptions import (
    ConfigurationError,
    DependencyError,
    DuplicateResource,
    ExecutionError,
    InitializationError,
    OperationCancelled,
    ResourceNotFound,
    ServiceError,
    ServiceUnavailable,
    ValidationError,
)
from app.services.factory import create_service
from app.services.flashcard_service import FlashcardService
from app.services.folder_service import FolderService, FolderSummary
from app.services.manager import ServiceManager, get_service_manager
from app.services.pipeline_service import PipelineService
from app.services.quiz_service import QuizService
from app.services.registry import (
    SERVICE_NAMES,
    get_service_class,
    list_registered_services,
    register_service,
    service_exists,
)
from app.services.retrieval_service import RetrievalService
from app.services.review_service import ReviewService
from app.services.study_material_service import (
    StudyMaterialOutcome,
    StudyMaterialService,
    StudyMaterialsResult,
)
from app.services.transcript_service import TranscriptService
from app.services.types import (
    ExecutionState,
    HealthState,
    HealthStatus,
    OperationResult,
    ServiceMetadata,
    ServiceResult,
    ServiceStatus,
)
from app.services.user_service import UserProgress, UserService
from app.services.video_service import VideoService, VideoStatusSnapshot

from app.services.registry import _register_builtin_services

_register_builtin_services()

__all__ = [
    # Base
    "BaseService",
    # Concrete services
    "VideoService",
    "TranscriptService",
    "EmbeddingService",
    "RetrievalService",
    "ArtifactService",
    "QuizService",
    "FlashcardService",
    "StudyMaterialService",
    "StudyMaterialOutcome",
    "StudyMaterialsResult",
    "ReviewService",
    "AttemptService",
    "CourseService",
    "FolderService",
    "UserService",
    "PipelineService",
    # Lifecycle
    "ServiceManager",
    "get_service_manager",
    "create_service",
    "register_service",
    "get_service_class",
    "service_exists",
    "list_registered_services",
    "SERVICE_NAMES",
    # Exceptions
    "ServiceError",
    "InitializationError",
    "ValidationError",
    "DependencyError",
    "ExecutionError",
    "ConfigurationError",
    "OperationCancelled",
    "ResourceNotFound",
    "DuplicateResource",
    "ServiceUnavailable",
    # Types
    "ServiceStatus",
    "ExecutionState",
    "HealthState",
    "HealthStatus",
    "ServiceMetadata",
    "ServiceResult",
    "OperationResult",
    # Service-specific result types
    "VideoStatusSnapshot",
    "CourseStatistics",
    "FolderSummary",
    "UserProgress",
]
