"""Course CRUD routes."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_course_service, get_current_user, require_owner
from app.database.models.user import User, UserRole
from app.schemas.common import MessageResponse
from app.schemas.course import (
    CourseCreateRequest,
    CourseListResponse,
    CourseResponse,
    CourseStatisticsResponse,
    CourseUpdateRequest,
)
from app.services import CourseService

__all__ = ["router"]

router = APIRouter(prefix="/courses", tags=["Courses"])


def _check_course_ownership(course: "Course", current_user: User) -> None:
    """Check if current_user owns the course or is admin."""
    if current_user.role == UserRole.ADMIN:
        return
    if course.owner_id is not None and course.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this course")


@router.post(
    "",
    response_model=CourseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a course",
)
async def create_course(
    payload: CourseCreateRequest,
    course_service: Annotated[CourseService, Depends(get_course_service)],
    current_user: Annotated[User, Depends(require_owner)],
) -> CourseResponse:
    """Create a new course.

    Args:
        payload: The course to create.
        course_service: The ready course service.
        current_user: The authenticated caller (becomes course owner).

    Returns:
        The created course record.
    """
    result = await course_service.create(name=payload.name, description=payload.description, owner_id=current_user.id)
    return CourseResponse.model_validate(result.data)


@router.get(
    "",
    response_model=CourseListResponse,
    summary="List courses",
)
async def list_courses(
    course_service: Annotated[CourseService, Depends(get_course_service)],
    current_user: Annotated[User, Depends(get_current_user)],
    owner_id: Annotated[Optional[int], Query(description="Restrict results to one owner's courses (admin only).")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> CourseListResponse:
    """List courses, optionally scoped to an owner.

    Non-admin users only see their own courses. Admins can filter by owner_id.

    Args:
        course_service: The ready course service.
        current_user: The authenticated caller.
        owner_id: Optional owner id to filter by (admin only).
        offset: Number of matching rows to skip.
        limit: Maximum number of rows to return.

    Returns:
        The matching courses.
    """
    # Enforce ownership: non-admin users only see their own courses
    effective_owner_id = owner_id if current_user.role == UserRole.ADMIN else current_user.id
    result = await course_service.list(owner_id=effective_owner_id, offset=offset, limit=limit)
    return CourseListResponse(items=[CourseResponse.model_validate(course) for course in result.data])


@router.get(
    "/{course_id}",
    response_model=CourseResponse,
    summary="Fetch a course",
)
async def get_course(
    course_id: int,
    course_service: Annotated[CourseService, Depends(get_course_service)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> CourseResponse:
    """Fetch a single course by id.

    Args:
        course_id: Primary key of the course to fetch.
        course_service: The ready course service.
        current_user: The authenticated caller.

    Returns:
        The course record.

    Raises:
        HTTPException: 403 if not authorized.
    """
    result = await course_service.fetch(course_id=course_id)
    course = result.data
    _check_course_ownership(course, current_user)
    return CourseResponse.model_validate(course)


@router.patch(
    "/{course_id}",
    response_model=CourseResponse,
    summary="Update a course",
)
async def update_course(
    course_id: int,
    payload: CourseUpdateRequest,
    course_service: Annotated[CourseService, Depends(get_course_service)],
    current_user: Annotated[User, Depends(require_owner)],
) -> CourseResponse:
    """Update a course's metadata.

    Args:
        course_id: Primary key of the course to update.
        payload: The fields to change.
        course_service: The ready course service.
        current_user: The authenticated caller.

    Returns:
        The updated course record.

    Raises:
        HTTPException: 403 if not authorized.
    """
    result = await course_service.fetch(course_id=course_id)
    course = result.data
    _check_course_ownership(course, current_user)
    result = await course_service.update(course_id=course_id, name=payload.name, description=payload.description)
    return CourseResponse.model_validate(result.data)


@router.delete(
    "/{course_id}",
    response_model=MessageResponse,
    summary="Delete a course",
)
async def delete_course(
    course_id: int,
    course_service: Annotated[CourseService, Depends(get_course_service)],
    current_user: Annotated[User, Depends(require_owner)],
) -> MessageResponse:
    """Delete a course record.

    Args:
        course_id: Primary key of the course to delete.
        course_service: The ready course service.
        current_user: The authenticated caller.

    Returns:
        The outcome of the deletion.

    Raises:
        HTTPException: 403 if not authorized.
    """
    result = await course_service.fetch(course_id=course_id)
    course = result.data
    _check_course_ownership(course, current_user)
    result = await course_service.delete(course_id=course_id)
    return MessageResponse(
        success=result.success,
        message=result.message,
        operation=result.operation,
        duration_ms=result.duration_ms,
    )


@router.get(
    "/{course_id}/statistics",
    response_model=CourseStatisticsResponse,
    summary="Fetch a course's video statistics",
)
async def get_course_statistics(
    course_id: int,
    course_service: Annotated[CourseService, Depends(get_course_service)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> CourseStatisticsResponse:
    """Compute video-count statistics for a course.

    Args:
        course_id: Primary key of the course.
        course_service: The ready course service.
        current_user: The authenticated caller.

    Returns:
        The course's video statistics.

    Raises:
        HTTPException: 403 if not authorized.
    """
    result = await course_service.fetch(course_id=course_id)
    course = result.data
    _check_course_ownership(course, current_user)
    result = await course_service.statistics(course_id=course_id)
    stats = result.data
    return CourseStatisticsResponse(
        course_id=stats.course_id,
        video_count=stats.video_count,
        ready_count=stats.ready_count,
        failed_count=stats.failed_count,
    )
