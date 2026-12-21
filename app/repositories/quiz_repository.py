"""Persistence layer for the ``Quiz`` entity and its attempts.

Stores quizzes and the attempts learners make against them. This
repository never generates quiz content and never calls an LLM
provider — see the module docstring in :mod:`app.repositories.base`
for why the mapped classes are injected rather than imported.

Quiz attempts are typically a distinct mapped entity (``QuizAttempt``)
from ``Quiz`` itself, so :meth:`QuizRepository.save_attempt` accepts
the attempt's mapped class the same way the repository's constructor
accepts the quiz's.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository

T = TypeVar("T")
A = TypeVar("A")

__all__ = ["QuizRepository"]


class QuizRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Quiz`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Quiz`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Quiz`` entity class.
        """
        super().__init__(session, model)

    async def get(self, quiz_id: Any) -> Optional[T]:
        """Fetch a quiz by primary key.

        Args:
            quiz_id: The quiz's primary key.

        Returns:
            The matching quiz, or ``None`` if not found.
        """
        return await self.get_by_id(quiz_id)

    async def find_by_video(
        self,
        video_id: Any,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List quizzes generated for a given video/lecture.

        Args:
            video_id: The owning video's primary key.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching quizzes.
        """
        return await self.list(offset=offset, limit=limit, video_id=video_id)

    async def save_attempt(self, attempt: A) -> A:
        """Persist a learner's attempt at a quiz.

        Args:
            attempt: A fully constructed, not-yet-persisted attempt
                instance (typically a ``QuizAttempt`` mapped entity,
                distinct from ``Quiz``).

        Returns:
            The persisted attempt, refreshed with database-generated
            values.
        """
        self.session.add(attempt)
        await self._flush_and_refresh(attempt, label=type(attempt).__name__)
        return attempt

    async def list_attempts(
        self,
        attempt_model: type[A],
        *,
        quiz_id: Optional[Any] = None,
        user_id: Optional[Any] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[A]:
        """List quiz attempts, optionally scoped to a quiz and/or user.

        Args:
            attempt_model: The mapped attempt entity class to query.
            quiz_id: Optionally restrict results to attempts at one
                quiz.
            user_id: Optionally restrict results to attempts by one
                user.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching attempts.
        """
        attempts_repo: BaseRepository[A] = BaseRepository(self.session, attempt_model)
        filters: dict[str, Any] = {}
        if quiz_id is not None:
            filters["quiz_id"] = quiz_id
        if user_id is not None:
            filters["user_id"] = user_id
        return await attempts_repo.list(offset=offset, limit=limit, **filters)

    async def attempt_statistics(
        self,
        attempt_model: type[A],
        quiz_id: Any,
    ) -> dict[str, Any]:
        """Compute basic attempt statistics for one quiz.

        Args:
            attempt_model: The mapped attempt entity class to query.
            quiz_id: The quiz's primary key.

        Returns:
            A dict with ``attempt_count`` (total attempts recorded for
            this quiz). Callers needing richer aggregates (average
            score, pass rate, etc.) should extend this once the
            attempt model's scoring fields are defined.
        """
        attempts_repo: BaseRepository[A] = BaseRepository(self.session, attempt_model)
        attempt_count = await attempts_repo.count(quiz_id=quiz_id)
        return {"attempt_count": attempt_count}

    async def delete(self, quiz_id: Any) -> bool:  # type: ignore[override]
        """Delete a quiz by primary key.

        Args:
            quiz_id: The primary key of the quiz to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(quiz_id)
