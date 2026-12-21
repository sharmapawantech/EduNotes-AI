"""Business orchestration for the course lifecycle.

``CourseService`` coordinates persisting
:class:`~app.database.models.course.Course` rows via
:class:`~app.repositories.course_repository.CourseRepository`, and
deriving course-level statistics from
:class:`~app.repositories.video_repository.VideoRepository` (both
reached through the same
:class:`~app.repositories.unit_of_work.UnitOfWork` session). It
performs no AI computation and calls no gateway.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.database.models.course import Course
from app.database.models.video import Video
from app.database.session import SessionFactory
from app.repositories import CourseRepository, UnitOfWork, VideoRepository
from app.services.base import BaseService
from app.services.exceptions import ResourceNotFound, ValidationError
from app.services.types import ExecutionState, OperationResult, ServiceResult

__all__ = ["CourseService", "CourseStatistics"]


@dataclass(frozen=True, slots=True)
class CourseStatistics:
    """Aggregate video counts for a single course.

    Attributes:
        course_id: Primary key of the course.
        video_count: Total videos in the course.
        ready_count: Videos with ``status == "ready"``.
        failed_count: Videos with ``status == "failed"``.
    """

    course_id: int
    video_count: int
    ready_count: int
    failed_count: int


class CourseService(BaseService):
    """Orchestrates course creation, metadata, and video statistics."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            session_factory: Shared database session factory, used to
                open a :class:`~app.repositories.unit_of_work.UnitOfWork`
                per operation.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="course",
            description="Manages course records and derives their video statistics.",
            dependencies=("session_factory",),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _get_course_or_raise(self, repo: CourseRepository, course_id: int) -> Course:
        """Fetch a course by id, raising a service-layer error if missing.

        Args:
            repo: The course repository to query.
            course_id: Primary key of the course to fetch.

        Returns:
            The matching course.

        Raises:
            ResourceNotFound: If no course exists with ``course_id``.
        """
        course = await repo.find(course_id)
        if course is None:
            raise ResourceNotFound(
                f"No course found with id={course_id!r}.",
                service_name=self.name,
                resource_id=course_id,
            )
        return course

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def create(
        self,
        *,
        name: str,
        description: Optional[str] = None,
        owner_id: Optional[int] = None,
    ) -> ServiceResult[Course]:
        """Create a new course.

        Args:
            name: Display name of the course.
            description: Optional longer description.
            owner_id: Primary key of the owning user, if any.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            created course.

        Raises:
            ValidationError: If ``name`` is empty.
        """
        started_at = self._start_operation("create")
        if not name:
            self._fail_operation("create", started_at, ValueError("empty name"))
            raise ValidationError("name must not be empty.", service_name=self.name)

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(CourseRepository, Course)
            course = await repo.create(Course(name=name, description=description, owner_id=owner_id))
            await uow.commit()

        self._complete_operation("create", started_at)
        return ServiceResult.ok(course, started_at=started_at)

    async def update(
        self,
        *,
        course_id: int,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> ServiceResult[Course]:
        """Update a course's metadata.

        Args:
            course_id: Primary key of the course to update.
            name: New display name, if changing.
            description: New description, if changing.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            updated course.

        Raises:
            ResourceNotFound: If no course exists with ``course_id``.
        """
        started_at = self._start_operation("update")
        values = {k: v for k, v in {"name": name, "description": description}.items() if v is not None}

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(CourseRepository, Course)
            await self._get_course_or_raise(repo, course_id)
            course = await repo.update(course_id, **values) if values else await repo.find(course_id)
            await uow.commit()

        self._complete_operation("update", started_at)
        return ServiceResult.ok(course, started_at=started_at)  # type: ignore[arg-type]

    async def delete(self, *, course_id: int) -> OperationResult:
        """Delete a course record.

        Videos referencing this course are not cascaded or modified —
        that orchestration belongs to
        :class:`~app.services.video_service.VideoService`, which owns
        the video lifecycle.

        Args:
            course_id: Primary key of the course to delete.

        Returns:
            The outcome of the deletion.

        Raises:
            ResourceNotFound: If no course exists with ``course_id``.
        """
        started_at = self._start_operation("delete")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(CourseRepository, Course)
            await self._get_course_or_raise(repo, course_id)
            await repo.delete(course_id)
            await uow.commit()

        duration_ms = self._complete_operation("delete", started_at)
        return OperationResult(
            operation="delete",
            success=True,
            message=f"Course {course_id} deleted.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )

    async def fetch(self, *, course_id: int) -> ServiceResult[Course]:
        """Fetch a single course by id.

        Args:
            course_id: Primary key of the course to fetch.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            course.

        Raises:
            ResourceNotFound: If no course exists with ``course_id``.
        """
        started_at = self._start_operation("fetch")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(CourseRepository, Course)
            course = await self._get_course_or_raise(repo, course_id)

        self._complete_operation("fetch", started_at)
        return ServiceResult.ok(course, started_at=started_at)

    async def list(
        self, *, owner_id: Optional[int] = None, offset: int = 0, limit: int = 100
    ) -> ServiceResult[list[Course]]:
        """List courses, optionally scoped to an owner.

        Args:
            owner_id: Optionally restrict results to one owner's
                courses.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            matching courses.
        """
        started_at = self._start_operation("list")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(CourseRepository, Course)
            filters = {"owner_id": owner_id} if owner_id is not None else {}
            courses = await repo.list(offset=offset, limit=limit, **filters)

        self._complete_operation("list", started_at)
        return ServiceResult.ok(courses, started_at=started_at)

    async def statistics(self, *, course_id: int) -> ServiceResult[CourseStatistics]:
        """Compute video-count statistics for a course.

        Args:
            course_id: Primary key of the course.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            course's :class:`CourseStatistics`.

        Raises:
            ResourceNotFound: If no course exists with ``course_id``.
        """
        started_at = self._start_operation("statistics")
        async with UnitOfWork(self._session_factory) as uow:
            course_repo = uow.repository(CourseRepository, Course)
            await self._get_course_or_raise(course_repo, course_id)

            video_repo = uow.repository(VideoRepository, Video)
            video_count = await video_repo.count(course_id=course_id)
            ready_count = await video_repo.count(course_id=course_id, status="ready")
            failed_count = await video_repo.count(course_id=course_id, status="failed")

        stats = CourseStatistics(
            course_id=course_id,
            video_count=video_count,
            ready_count=ready_count,
            failed_count=failed_count,
        )
        self._complete_operation("statistics", started_at)
        return ServiceResult.ok(stats, started_at=started_at)
