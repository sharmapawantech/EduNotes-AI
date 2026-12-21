"""Persistence layer for isolated RAG chat conversations and messages."""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import RepositoryError

T = TypeVar("T")

__all__ = ["ConversationRepository", "ChatMessageRepository"]


class ConversationRepository(BaseRepository[T], Generic[T]):
    """Repository for ``ChatConversation`` rows with strict identity scoping."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        super().__init__(session, model)

    async def list_for_owner(
        self,
        owner_user_id: int,
        *,
        video_id: Optional[int] = None,
        limit: int = 50,
    ) -> list[T]:
        stmt = select(self.model).where(self.model.owner_user_id == owner_user_id)  # type: ignore[attr-defined]
        if video_id is not None:
            stmt = stmt.where(self.model.video_id == video_id)  # type: ignore[attr-defined]
        stmt = stmt.order_by(self.model.updated_at.desc(), self.model.id.desc()).limit(limit)  # type: ignore[attr-defined]
        try:
            result = await self.session.execute(stmt)
        except Exception as exc:  # noqa: BLE001
            raise RepositoryError(f"Failed to list owner conversations: {exc}", entity_name=self._model_name()) from exc
        return list(result.scalars().all())

    async def list_for_visitor(
        self,
        visitor_session_hash: str,
        *,
        video_id: Optional[int] = None,
        limit: int = 50,
    ) -> list[T]:
        stmt = select(self.model).where(
            self.model.visitor_session_hash == visitor_session_hash,  # type: ignore[attr-defined]
            self.model.owner_user_id.is_(None),  # type: ignore[attr-defined]
        )
        if video_id is not None:
            stmt = stmt.where(self.model.video_id == video_id)  # type: ignore[attr-defined]
        stmt = stmt.order_by(self.model.updated_at.desc(), self.model.id.desc()).limit(limit)  # type: ignore[attr-defined]
        try:
            result = await self.session.execute(stmt)
        except Exception as exc:  # noqa: BLE001
            raise RepositoryError(
                f"Failed to list visitor conversations: {exc}", entity_name=self._model_name()
            ) from exc
        return list(result.scalars().all())


class ChatMessageRepository(BaseRepository[T], Generic[T]):
    """Repository for ``ChatMessage`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        super().__init__(session, model)

    async def list_for_conversation(self, conversation_id: int, *, limit: int = 100) -> list[T]:
        stmt = (
            select(self.model)
            .where(self.model.conversation_id == conversation_id)  # type: ignore[attr-defined]
            .order_by(self.model.created_at.asc(), self.model.id.asc())  # type: ignore[attr-defined]
            .limit(limit)
        )
        try:
            result = await self.session.execute(stmt)
        except Exception as exc:  # noqa: BLE001
            raise RepositoryError(f"Failed to list chat messages: {exc}", entity_name=self._model_name()) from exc
        return list(result.scalars().all())
