"""Dependency injection providers for the Application Layer.

Every route depends on this module (never on
:mod:`app.services.manager`, a concrete service module, or any lower
layer directly) to obtain a ready-to-use Business Service Layer
service. This is the single place the dependency chain

    Routes -> Dependency Provider -> ServiceManager -> Business Services

is anchored: each ``get_*_service`` function below is a thin
``async def`` FastAPI dependency that calls
:func:`app.services.get_service_manager` and asks it for exactly one
named service.
"""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Request, status

from app.api.auth import (
    VISITOR_SESSION_COOKIE,
    VISITOR_SESSION_HEADER,
    decode_access_token,
    hash_session_token,
    oauth2_scheme,
    verify_visitor_session_token,
)
from app.config import Settings, get_settings
from app.config.constants import UserRole
from app.database.models.user import User
from app.services import (
    ArtifactService,
    AttemptService,
    CourseService,
    EmbeddingService,
    FlashcardService,
    FolderService,
    PipelineService,
    QuizService,
    ResourceNotFound,
    RetrievalService,
    ReviewService,
    ServiceManager,
    ServiceUnavailable,
    StudyMaterialService,
    TranscriptService,
    UserService,
    VideoService,
    get_service_manager,
)

__all__ = [
    "get_settings_dependency",
    "get_manager",
    "get_video_service",
    "get_transcript_service",
    "get_embedding_service",
    "get_retrieval_service",
    "get_artifact_service",
    "get_quiz_service",
    "get_flashcard_service",
    "get_study_material_service",
    "get_study_session",
    "get_review_service",
    "get_attempt_service",
    "get_course_service",
    "get_folder_service",
    "get_user_service",
    "get_pipeline_service",
    "get_current_user",
    "get_optional_user",
    "require_owner",
    "get_verified_visitor_session_hash",
]


def get_settings_dependency() -> Settings:
    """FastAPI dependency wrapping :func:`app.config.get_settings`.

    Returns:
        The cached application settings.
    """
    return get_settings()


async def get_manager() -> ServiceManager:
    """Resolve the process-wide :class:`~app.services.manager.ServiceManager`.

    Returns:
        The shared, singleton service manager.
    """
    return await get_service_manager()


async def get_video_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> VideoService:
    """Resolve the ready :class:`~app.services.video_service.VideoService`."""
    service = await manager.get_service("video")
    return service  # type: ignore[return-value]


async def get_transcript_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> TranscriptService:
    """Resolve the ready :class:`~app.services.transcript_service.TranscriptService`."""
    service = await manager.get_service("transcript")
    return service  # type: ignore[return-value]


async def get_embedding_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> EmbeddingService:
    """Resolve the ready :class:`~app.services.embedding_service.EmbeddingService`."""
    service = await manager.get_service("embedding")
    return service  # type: ignore[return-value]


async def get_retrieval_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> RetrievalService:
    """Resolve the ready :class:`~app.services.retrieval_service.RetrievalService`."""
    service = await manager.get_service("retrieval")
    return service  # type: ignore[return-value]


async def get_artifact_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> ArtifactService:
    """Resolve the ready :class:`~app.services.artifact_service.ArtifactService`."""
    service = await manager.get_service("artifact")
    return service  # type: ignore[return-value]


async def get_quiz_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> QuizService:
    """Resolve the ready :class:`~app.services.quiz_service.QuizService`."""
    service = await manager.get_service("quiz")
    return service  # type: ignore[return-value]


async def get_flashcard_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> FlashcardService:
    """Resolve the ready :class:`~app.services.flashcard_service.FlashcardService`."""
    service = await manager.get_service("flashcard")
    return service  # type: ignore[return-value]


async def get_study_material_service(
    manager: Annotated[ServiceManager, Depends(get_manager)],
) -> StudyMaterialService:
    """Resolve the ready :class:`~app.services.study_material_service.StudyMaterialService`."""
    service = await manager.get_service("study_material")
    return service  # type: ignore[return-value]


async def get_study_session():
    """Yield a database session for the video-scoped quiz/flashcard queries.

    Kept as its own dependency so tests (and any future read replica) can
    swap the session source without touching the routes.
    """
    from app.database import get_database_manager

    db_mgr = await get_database_manager()
    session_factory = await db_mgr.get_session_factory()
    async with session_factory.session() as session:
        yield session


async def get_review_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> ReviewService:
    """Resolve the ready :class:`~app.services.review_service.ReviewService`."""
    service = await manager.get_service("review")
    return service  # type: ignore[return-value]


async def get_attempt_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> AttemptService:
    """Resolve the ready :class:`~app.services.attempt_service.AttemptService`."""
    service = await manager.get_service("attempt")
    return service  # type: ignore[return-value]


async def get_course_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> CourseService:
    """Resolve the ready :class:`~app.services.course_service.CourseService`."""
    service = await manager.get_service("course")
    return service  # type: ignore[return-value]


async def get_folder_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> FolderService:
    """Resolve the ready :class:`~app.services.folder_service.FolderService`."""
    service = await manager.get_service("folder")
    return service  # type: ignore[return-value]


async def get_user_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> UserService:
    """Resolve the ready :class:`~app.services.user_service.UserService`."""
    service = await manager.get_service("user")
    return service  # type: ignore[return-value]


async def get_pipeline_service(manager: Annotated[ServiceManager, Depends(get_manager)]) -> PipelineService:
    """Resolve the ready :class:`~app.services.pipeline_service.PipelineService`."""
    service = await manager.get_service("pipeline")
    return service  # type: ignore[return-value]


async def get_current_user(
    token: Annotated[Optional[str], Depends(oauth2_scheme)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> User:
    """Resolve and validate the authenticated user for a protected route.

    Decodes the bearer token (see :mod:`app.api.auth`), then confirms
    the claimed account still exists via
    :class:`~app.services.user_service.UserService` — going through
    the Service Layer rather than querying
    :class:`~app.repositories.user_repository.UserRepository`
    directly, so this dependency stays inside the documented
    dependency chain.

    Args:
        token: The raw bearer token, if the request supplied one.
        user_service: The ready user service.

    Returns:
        The authenticated user's ORM record.

    Raises:
        fastapi.HTTPException: 401, if no token was supplied, it is
            invalid/expired, or the account no longer exists.
    """
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(token)
    try:
        result = await user_service.fetch(user_id=payload.user_id)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account for this token no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except ServiceUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="User service is not currently available.",
        ) from exc
    return result.data  # type: ignore[return-value]


async def get_optional_user(
    token: Annotated[Optional[str], Depends(oauth2_scheme)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> Optional[User]:
    """Resolve the authenticated user if a valid token was supplied, else ``None``.

    Used by routes that personalize their response when a caller is
    authenticated but otherwise remain publicly accessible.

    Args:
        token: The raw bearer token, if the request supplied one.
        user_service: The ready user service.

    Returns:
        The authenticated user, or ``None`` if no valid token was
        presented.
    """
    if token is None:
        return None
    try:
        payload = decode_access_token(token)
        result = await user_service.fetch(user_id=payload.user_id)
    except (HTTPException, ResourceNotFound, ServiceUnavailable):
        return None
    return result.data  # type: ignore[return-value]


async def require_owner(user: Annotated[User, Depends(get_current_user)]) -> User:
    """Enforce single-owner access (owner account has ``role == 'admin'``)."""
    if user.role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner access required.",
        )
    return user


def get_verified_visitor_session_hash(request: Request) -> Optional[str]:
    """Extract and HMAC-verify a visitor session token from cookie or header.

    Returns its SHA-256 hash, or ``None`` if absent or tampered with.
    """
    raw = request.cookies.get(VISITOR_SESSION_COOKIE) or request.headers.get(VISITOR_SESSION_HEADER)
    verified = verify_visitor_session_token(raw)
    if not verified:
        return None
    return hash_session_token(verified)
