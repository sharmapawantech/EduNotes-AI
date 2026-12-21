"""User account and single-owner authentication routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import create_access_token
from app.api.dependencies import get_current_user, get_user_service, require_owner
from app.api.rate_limit import rate_limit
from app.config import Settings, get_settings
from app.database.models.user import User
from app.schemas.user import (
    TokenResponse,
    UserLoginRequest,
    UserProgressResponse,
    UserRegisterRequest,
    UserResponse,
    UserUpdateRequest,
)
from app.services import UserService
from app.services.exceptions import ResourceNotFound, ValidationError as ServiceValidationError

__all__ = ["router"]

router = APIRouter(prefix="/users", tags=["Users"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Registration disabled in single-owner mode",
    description="Public registration is disabled by default on this single-owner platform.",
)
async def register(
    payload: UserRegisterRequest,
    user_service: Annotated[UserService, Depends(get_user_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    """Reject public registration when ``SECURITY__ALLOW_PUBLIC_REGISTRATION`` is false."""
    if not settings.security.allow_public_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration is disabled on this single-owner platform.",
        )
    # Even if explicitly enabled in a custom environment, never grant admin/owner via public signup
    result = await user_service.create(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role="student",
    )
    user = result.data
    token = create_access_token(user_id=user.id, email=user.email, settings=settings)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.security.access_token_expire_minutes,
        user_id=user.id,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Owner sign in",
    dependencies=[Depends(rate_limit("login", limit_attr="rate_limit_login_per_minute"))],
)
async def login(
    payload: UserLoginRequest,
    user_service: Annotated[UserService, Depends(get_user_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    """Verify email/password and issue a signed JWT access token."""
    try:
        result = await user_service.verify_password(email=payload.email, password=payload.password)
    except (ResourceNotFound, ServiceValidationError) as exc:
        # Keep the response identical for unknown emails and wrong passwords.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = result.data
    token = create_access_token(user_id=user.id, email=user.email, settings=settings)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.security.access_token_expire_minutes,
        user_id=user.id,
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Fetch the authenticated account profile",
)
async def get_profile(current_user: Annotated[User, Depends(get_current_user)]) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update the owner profile",
)
async def update_profile(
    payload: UserUpdateRequest,
    current_user: Annotated[User, Depends(require_owner)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> UserResponse:
    result = await user_service.update(user_id=current_user.id, full_name=payload.full_name)
    return UserResponse.model_validate(result.data)


@router.get(
    "/me/progress",
    response_model=UserProgressResponse,
    summary="Fetch aggregate library progress",
)
async def get_progress(
    current_user: Annotated[User, Depends(require_owner)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> UserProgressResponse:
    result = await user_service.progress(user_id=current_user.id)
    progress = result.data
    return UserProgressResponse(
        user_id=progress.user_id,
        course_count=progress.course_count,
        video_count=progress.video_count,
        ready_video_count=progress.ready_video_count,
    )


@router.get(
    "/me/history",
    response_model=UserProgressResponse,
    summary="Fetch aggregate library summary",
)
async def get_history(
    current_user: Annotated[User, Depends(require_owner)],
    user_service: Annotated[UserService, Depends(get_user_service)],
) -> UserProgressResponse:
    result = await user_service.progress(user_id=current_user.id)
    progress = result.data
    return UserProgressResponse(
        user_id=progress.user_id,
        course_count=progress.course_count,
        video_count=progress.video_count,
        ready_video_count=progress.ready_video_count,
    )
