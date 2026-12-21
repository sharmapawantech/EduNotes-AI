"""Business orchestration for the user account lifecycle.

``UserService`` coordinates persisting
:class:`~app.database.models.user.User` rows via
:class:`~app.repositories.user_repository.UserRepository`, and
deriving a user's course/video progress from
:class:`~app.repositories.course_repository.CourseRepository` and
:class:`~app.repositories.video_repository.VideoRepository` (reached
through the same
:class:`~app.repositories.unit_of_work.UnitOfWork` session).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from passlib.context import CryptContext

from app.config.constants import UserRole
from app.database.models.course import Course
from app.database.models.user import User
from app.database.models.video import Video
from app.database.session import SessionFactory
from app.repositories import CourseRepository, UnitOfWork, UserRepository, VideoRepository
from app.services.base import BaseService
from app.services.exceptions import ExecutionError, ResourceNotFound, ValidationError
from app.services.types import ExecutionState, OperationResult, ServiceResult

__all__ = ["UserService", "UserProgress"]

# Password hashing context using bcrypt
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


@dataclass(frozen=True, slots=True)
class UserProgress:
    """A user's aggregate course/video progress.

    Attributes:
        user_id: Primary key of the user.
        course_count: Number of courses the user owns.
        video_count: Total videos across the user's courses.
        ready_video_count: Videos with ``status == "ready"`` across
            the user's courses.
    """

    user_id: int
    course_count: int
    video_count: int
    ready_video_count: int


class UserService(BaseService):
    """Orchestrates user account records and their course/video progress."""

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
            name="user",
            description="Manages user account records and derives their course/video progress.",
            dependencies=("session_factory",),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _get_user_or_raise(self, repo: UserRepository, user_id: int) -> User:
        """Fetch a user by id, raising a service-layer error if missing.

        Args:
            repo: The user repository to query.
            user_id: Primary key of the user to fetch.

        Returns:
            The matching user.

        Raises:
            ResourceNotFound: If no user exists with ``user_id``.
        """
        user = await repo.get_by_id(user_id)
        if user is None:
            raise ResourceNotFound(
                f"No user found with id={user_id!r}.",
                service_name=self.name,
                resource_id=user_id,
            )
        return user

    def _hash_password(self, password: str) -> str:
        """Hash a plaintext password using bcrypt."""
        return pwd_context.hash(password)

    def _verify_password(self, plain_password: str, hashed_password: str) -> bool:
        """Verify a plaintext password against its bcrypt hash."""
        return pwd_context.verify(plain_password, hashed_password)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def create(self, *, email: str, full_name: Optional[str] = None, password: str, role: str = "student") -> ServiceResult[User]:
        """Create a new user account with hashed password."""
        started_at = self._start_operation("create")
        if not email:
            self._fail_operation("create", started_at, ValueError("empty email"))
            raise ValidationError("email must not be empty.", service_name=self.name)
        if not password:
            self._fail_operation("create", started_at, ValueError("empty password"))
            raise ValidationError("password must not be empty.", service_name=self.name)

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(UserRepository, User)
            if await repo.exists(email=email.lower()):
                self._fail_operation("create", started_at, ValueError("email exists"))
                raise ValidationError(
                    f"Account with email={email!r} already exists.",
                    service_name=self.name,
                )
            user = await repo.create(
                User(
                    email=email.lower(),
                    full_name=full_name,
                    password_hash=self._hash_password(password),
                    role=role,
                )
            )
            await uow.commit()

        self._complete_operation("create", started_at)
        return ServiceResult.ok(user, started_at=started_at)

    async def fetch(self, *, user_id: int) -> ServiceResult[User]:
        """Fetch a single user by id.

        Args:
            user_id: Primary key of the user to fetch.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            user.

        Raises:
            ResourceNotFound: If no user exists with ``user_id``.
        """
        started_at = self._start_operation("fetch")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(UserRepository, User)
            user = await self._get_user_or_raise(repo, user_id)

        self._complete_operation("fetch", started_at)
        return ServiceResult.ok(user, started_at=started_at)

    async def fetch_by_email(self, *, email: str) -> ServiceResult[User]:
        """Fetch a single user by email address.

        Args:
            email: The email address to look up.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            user.

        Raises:
            ResourceNotFound: If no user exists with the given email.
        """
        started_at = self._start_operation("fetch_by_email")
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(UserRepository, User)
                user = await repo.find_by_email(email.lower())
                if user is None:
                    raise ResourceNotFound(
                        f"No user found with email={email!r}.",
                        service_name=self.name,
                        resource_id=email,
                    )
        except ResourceNotFound:
            raise
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("fetch_by_email", started_at, exc)
            from app.services.exceptions import ExecutionError
            raise ExecutionError(f"Failed to fetch user by email: {exc}", service_name=self.name) from exc

        self._complete_operation("fetch_by_email", started_at)
        return ServiceResult.ok(user, started_at=started_at)

    async def verify_password(self, *, email: str, password: str) -> ServiceResult[User]:
        """Verify email/password and return user if valid."""
        started_at = self._start_operation("verify_password")
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(UserRepository, User)
                user = await repo.find_by_email(email.lower())
                if user is None:
                    self._fail_operation("verify_password", started_at, ValueError("user not found"))
                    raise ResourceNotFound(
                        f"No account found for email={email!r}.",
                        service_name=self.name,
                        resource_id=email,
                    )
                if not self._verify_password(password, user.password_hash):
                    self._fail_operation("verify_password", started_at, ValueError("invalid password"))
                    raise ValidationError(
                        "Invalid credentials.",
                        service_name=self.name,
                    )
        except (ResourceNotFound, ValidationError):
            raise
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("verify_password", started_at, exc)
            raise ExecutionError(f"Password verification failed: {exc}", service_name=self.name) from exc

        self._complete_operation("verify_password", started_at)
        return ServiceResult.ok(user, started_at=started_at)

    async def update(self, *, user_id: int, full_name: Optional[str] = None) -> ServiceResult[User]:
        """Update a user's profile fields.

        Args:
            user_id: Primary key of the user to update.
            full_name: New display name, if changing.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            updated user.

        Raises:
            ResourceNotFound: If no user exists with ``user_id``.
        """
        started_at = self._start_operation("update")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(UserRepository, User)
            await self._get_user_or_raise(repo, user_id)
            user = (
                await repo.update(user_id, full_name=full_name)
                if full_name is not None
                else await repo.get_by_id(user_id)
            )
            await uow.commit()

        self._complete_operation("update", started_at)
        return ServiceResult.ok(user, started_at=started_at)  # type: ignore[arg-type]

    async def delete(self, *, user_id: int) -> OperationResult:
        """Delete a user account.

        Args:
            user_id: Primary key of the user to delete.

        Returns:
            The outcome of the deletion.

        Raises:
            ResourceNotFound: If no user exists with ``user_id``.
        """
        started_at = self._start_operation("delete")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(UserRepository, User)
            await self._get_user_or_raise(repo, user_id)
            await repo.delete(user_id)
            await uow.commit()

        duration_ms = self._complete_operation("delete", started_at)
        return OperationResult(
            operation="delete",
            success=True,
            message=f"User {user_id} deleted.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )

    async def exists(self, *, email: str) -> bool:
        """Check whether an account already exists for an email address.

        Args:
            email: The email address to check.

        Returns:
            ``True`` if a user with this email exists.
        """
        started_at = self._start_operation("exists")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(UserRepository, User)
            found = await repo.exists(email=email.lower())

        self._complete_operation("exists", started_at)
        return found

    async def progress(self, *, user_id: int) -> ServiceResult[UserProgress]:
        """Compute a user's aggregate course/video progress.

        Args:
            user_id: Primary key of the user.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            user's :class:`UserProgress`.

        Raises:
            ResourceNotFound: If no user exists with ``user_id``.
        """
        started_at = self._start_operation("progress")
        async with UnitOfWork(self._session_factory) as uow:
            user_repo = uow.repository(UserRepository, User)
            await self._get_user_or_raise(user_repo, user_id)

            course_repo = uow.repository(CourseRepository, Course)
            courses = await course_repo.list(owner_id=user_id, limit=1_000_000)

            video_repo = uow.repository(VideoRepository, Video)
            video_count = 0
            ready_video_count = 0
            for course in courses:
                video_count += await video_repo.count(course_id=course.id)
                ready_video_count += await video_repo.count(course_id=course.id, status="ready")

        progress = UserProgress(
            user_id=user_id,
            course_count=len(courses),
            video_count=video_count,
            ready_video_count=ready_video_count,
        )
        self._complete_operation("progress", started_at)
        return ServiceResult.ok(progress, started_at=started_at)

    async def list_users(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> ServiceResult[tuple[list[User], int]]:
        """List all users with pagination.

        Args:
            page: 1-indexed page number.
            page_size: Number of items per page.

        Returns:
            ServiceResult wrapping (users, total_count).
        """
        started_at = self._start_operation("list_users")
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(UserRepository, User)
                items, total = await repo.list_paginated(page=page, page_size=page_size)
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("list_users", started_at, exc)
            from app.services.exceptions import ExecutionError
            raise ExecutionError(f"Failed to list users: {exc}", service_name=self.name) from exc

        self._complete_operation("list_users", started_at)
        return ServiceResult.ok((items, total), started_at=started_at)

    async def update_role(self, *, user_id: int, role: "UserRole") -> ServiceResult[User]:
        """Update a user's role.

        Args:
            user_id: Primary key of the user to update.
            role: New role to assign.

        Returns:
            ServiceResult wrapping the updated user.

        Raises:
            ResourceNotFound: If no user exists with user_id.
        """
        from app.database.models.user import UserRole
        started_at = self._start_operation("update_role")
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(UserRepository, User)
                user = await self._get_user_or_raise(repo, user_id)
                user = await repo.update(user_id, role=role)
                await uow.commit()
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("update_role", started_at, exc)
            from app.services.exceptions import ExecutionError
            raise ExecutionError(f"Failed to update user role: {exc}", service_name=self.name) from exc

        self._complete_operation("update_role", started_at)
        return ServiceResult.ok(user, started_at=started_at)


# ----------------------------------------------------------------------
# End-of-file notes
# ----------------------------------------------------------------------
# "Preferences" and cross-domain "history" (quiz/flashcard activity)
# are intentionally not implemented as separate methods here: no
# preferences model exists yet, and quiz/flashcard attempt data is
# keyed by ``student_name``/``roll_number`` in the legacy gateway-owned
# tables (see ``app.services.quiz_service`` and
# ``app.services.attempt_service``), not by this service's ``User.id``
# — there is no correlation to aggregate today without inventing a
# mapping that does not exist elsewhere in the system. ``progress()``
# implements the one form of user-level aggregation that is honestly
# derivable from data this service already owns.
