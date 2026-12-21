"""Business orchestration for retrieval-augmented question answering and isolated conversations."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.config.constants import UserRole
from app.database.models.conversation import ChatConversation, ChatMessage
from app.database.models.folder import Folder
from app.database.models.user import User
from app.database.models.video import Video
from app.database.session import SessionFactory
from app.gateways import GatewayManager, GatewayType, RetrievalGateway
from app.gateways import GatewayError as _GatewayError
from app.gateways.types import RetrievalResult, RetrievedChunk
from app.repositories import (
    ChatMessageRepository,
    ConversationRepository,
    FolderRepository,
    UnitOfWork,
    VideoRepository,
)
from app.services.base import BaseService
from app.services.exceptions import ExecutionError, ResourceNotFound, ValidationError
from app.services.types import ServiceResult

__all__ = ["RetrievalService"]

logger = logging.getLogger(__name__)

_CONTEXT_SEPARATOR = "\n\n---\n\n"
_WORD_RE = re.compile(r"[a-z0-9]{2,}")
_SEARCH_STOPWORDS = frozenset({"the", "and", "for", "are", "how", "what", "why", "with", "from", "that", "this", "does", "into", "about"})
_EXCERPT_CHARS = 320


def _keyword_score(text: Optional[str], phrase: str, tokens: list[str]) -> float:
    """1.0 for the whole phrase, else up to 0.8 by the share of query words present."""
    if not text or not tokens:
        return 0.0
    haystack = text.lower()
    if phrase in haystack:
        return 1.0
    present = sum(1 for t in tokens if t in haystack)
    share = present / len(tokens)
    return round(0.8 * share, 4) if share >= 0.5 else 0.0


def _source_keys_for_videos(videos: list[Video]) -> tuple[list[str], set[int]]:
    """Build exact FAISS filter identifiers (source stems + video IDs) for a set of videos."""
    sources: list[str] = []
    video_ids: set[int] = set()
    for video in videos:
        video_ids.add(int(video.id))
        sources.append(f"video_{video.id}")
        if video.object_key:
            filename = os.path.basename(video.object_key)
            name_without_ext = os.path.splitext(filename)[0]
            if name_without_ext:
                sources.append(name_without_ext)
    return sources, video_ids


class RetrievalService(BaseService):
    """Orchestrates strictly isolated RAG retrieval and conversation history."""

    def __init__(
        self,
        *,
        gateway_manager: GatewayManager,
        session_factory: SessionFactory,
        settings: Optional[object] = None,
    ) -> None:
        super().__init__(
            name="retrieval",
            description="Answers questions using retrieval-augmented generation over authorized transcripts.",
            dependencies=("gateway_manager", "session_factory"),
            settings=settings,
        )
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")
        self._session_factory = self._require_dependency(session_factory, "session_factory")

    async def _gateway(self) -> RetrievalGateway:
        gateway = await self._gateway_manager.get_gateway(GatewayType.RETRIEVAL)
        return gateway  # type: ignore[return-value]

    def _validate_query(self, query: str) -> None:
        if not query or not query.strip():
            raise ValidationError("query must not be empty.", service_name=self.name)

    def _is_owner(self, current_user: Optional[User]) -> bool:
        return current_user is not None and current_user.role == UserRole.ADMIN.value

    async def _resolve_authorization(
        self,
        *,
        current_user: Optional[User],
        video_id: Optional[int],
    ) -> tuple[list[str] | None, set[int] | None, Optional[Video]]:
        """Compute strict FAISS filters enforcing published-only access for public callers.

        Returns:
            ``(allowed_sources, allowed_video_ids, target_video)``

        Raises:
            ResourceNotFound: If ``video_id`` does not exist or is unpublished for a non-owner caller.
        """
        is_owner = self._is_owner(current_user)
        async with UnitOfWork(self._session_factory) as uow:
            video_repo = uow.repository(VideoRepository, Video)
            if video_id is not None:
                video = await video_repo.get(video_id)
                if video is None:
                    raise ResourceNotFound(
                        f"Video id={video_id} not found.",
                        service_name=self.name,
                        resource_id=video_id,
                    )
                if not is_owner and not video.is_published:
                    # Do not reveal existence of unpublished videos
                    raise ResourceNotFound(
                        f"Video id={video_id} not found.",
                        service_name=self.name,
                        resource_id=video_id,
                    )
                sources, video_ids = _source_keys_for_videos([video])
                return sources, video_ids, video

            # Corpus-wide search: owners can query all videos; visitors ONLY published videos
            if is_owner:
                return None, None, None
            published_videos = await video_repo.list(limit=10_000, is_published=True)
            if not published_videos:
                return [], set(), None
            sources, video_ids = _source_keys_for_videos(published_videos)
            return sources, video_ids, None

    async def _get_or_create_conversation(
        self,
        *,
        conversation_id: Optional[int],
        video_id: Optional[int],
        query: str,
        current_user: Optional[User],
        visitor_session_hash: Optional[str],
    ) -> tuple[Optional[ChatConversation], list[dict[str, str]]]:
        """Resolve an existing conversation strictly checking identity ownership, or create one."""
        is_owner = self._is_owner(current_user)
        if not is_owner and not visitor_session_hash:
            return None, []

        async with UnitOfWork(self._session_factory) as uow:
            conv_repo = uow.repository(ConversationRepository, ChatConversation)
            msg_repo = uow.repository(ChatMessageRepository, ChatMessage)

            if conversation_id is not None:
                conv = await conv_repo.get_by_id(conversation_id)
                if conv is None:
                    raise ResourceNotFound(
                        f"Conversation id={conversation_id} not found.",
                        service_name=self.name,
                        resource_id=conversation_id,
                    )
                if is_owner:
                    if conv.owner_user_id != current_user.id:  # type: ignore[union-attr]
                        raise ResourceNotFound(
                            f"Conversation id={conversation_id} not found.",
                            service_name=self.name,
                            resource_id=conversation_id,
                        )
                else:
                    if conv.owner_user_id is not None or conv.visitor_session_hash != visitor_session_hash:
                        raise ResourceNotFound(
                            f"Conversation id={conversation_id} not found.",
                            service_name=self.name,
                            resource_id=conversation_id,
                        )
                if video_id is not None and conv.video_id is not None and conv.video_id != video_id:
                    raise ValidationError("Conversation belongs to a different video.", service_name=self.name)
                existing_msgs = await msg_repo.list_for_conversation(conv.id, limit=20)
                history = [{"role": m.role, "content": m.content} for m in existing_msgs]
                return conv, history

            title = query.strip()[:80] or "New conversation"
            conv = await conv_repo.create(
                ChatConversation(
                    video_id=video_id,
                    owner_user_id=current_user.id if is_owner else None,  # type: ignore[union-attr]
                    visitor_session_hash=None if is_owner else visitor_session_hash,
                    title=title,
                )
            )
            await uow.commit()
            return conv, []

    async def _append_exchange(
        self,
        *,
        conversation_id: int,
        query: str,
        answer: str,
        chunks: tuple[RetrievedChunk, ...],
    ) -> None:
        citations = [
            {
                "text": c.text[:400],
                "source": c.source,
                "start_seconds": c.start_seconds,
                "end_seconds": c.end_seconds,
                "relevance_score": c.relevance_score,
                "video_id": c.video_id,
                "title": c.title,
            }
            for c in chunks
        ]
        async with UnitOfWork(self._session_factory) as uow:
            conv_repo = uow.repository(ConversationRepository, ChatConversation)
            msg_repo = uow.repository(ChatMessageRepository, ChatMessage)
            await msg_repo.create(
                ChatMessage(conversation_id=conversation_id, role="user", content=query)
            )
            await msg_repo.create(
                ChatMessage(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=answer,
                    citations_json=json.dumps(citations),
                )
            )
            await conv_repo.update(conversation_id, updated_at=datetime.now(timezone.utc))
            await uow.commit()

    async def retrieve(
        self,
        *,
        query: str,
        video_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        top_k: Optional[int] = None,
        verbose: bool = False,
        current_user: Optional[User] = None,
        visitor_session_hash: Optional[str] = None,
    ) -> ServiceResult[tuple[RetrievalResult, Optional[int]]]:
        """Answer a question with strict publication/video isolation and optional history persistence."""
        started_at = self._start_operation("retrieve")
        self._validate_query(query)

        allowed_sources, allowed_video_ids, target_video = await self._resolve_authorization(
            current_user=current_user,
            video_id=video_id,
        )
        conversation, history = await self._get_or_create_conversation(
            conversation_id=conversation_id,
            video_id=video_id,
            query=query,
            current_user=current_user,
            visitor_session_hash=visitor_session_hash,
        )

        try:
            gateway = await self._gateway()
            result = await gateway.retrieve(
                query=query,
                top_k=top_k,
                verbose=verbose,
                allowed_sources=allowed_sources,
                allowed_video_ids=allowed_video_ids,
                allow_multiple_per_source=(video_id is not None),
                video_title=target_video.title if target_video else None,
                conversation_history=history,
            )
        except _GatewayError as exc:
            self._fail_operation("retrieve", started_at, exc)
            raise ExecutionError(f"Retrieval failed: {exc}", service_name=self.name) from exc

        persisted_conv_id: Optional[int] = None
        if conversation is not None:
            await self._append_exchange(
                conversation_id=conversation.id,
                query=query,
                answer=result.answer,
                chunks=result.chunks,
            )
            persisted_conv_id = conversation.id

        self._complete_operation("retrieve", started_at)
        return ServiceResult.ok((result, persisted_conv_id), started_at=started_at)

    async def search_library(
        self,
        *,
        query: str,
        folder_id: Optional[int] = None,
        limit: int = 10,
    ) -> ServiceResult[dict[str, Any]]:
        """Search the PUBLISHED library: titles, descriptions and transcript passages.

        This is the public, visitor-facing search. It only ever considers
        published videos (the same allow-list the AI tutor uses), reuses the
        existing FAISS index through the retrieval gateway (no second vector
        store, no LLM call) and returns results grouped per video with the
        matching excerpt and its timestamp, so every hit is attributable.

        Returns:
            ``{"results": [...], "semantic_available": bool}``. If the
            transcript index cannot be searched, title/description matches
            are still returned and ``semantic_available`` is ``False``.
        """
        started_at = self._start_operation("search_library")
        self._validate_query(query)
        phrase = " ".join(query.lower().split())
        tokens = [t for t in _WORD_RE.findall(phrase) if t not in _SEARCH_STOPWORDS] or _WORD_RE.findall(phrase)

        async with UnitOfWork(self._session_factory) as uow:
            video_repo = uow.repository(VideoRepository, Video)
            published = await video_repo.list(limit=10_000, is_published=True)
            folder_names: dict[int, str] = {
                f.id: f.name for f in await uow.repository(FolderRepository, Folder).list(limit=10_000)
            }
        candidates = [v for v in published if folder_id is None or v.folder_id == folder_id]
        by_id = {int(v.id): v for v in candidates}

        hits: dict[int, dict[str, Any]] = {}

        def _hit(video: Video) -> dict[str, Any]:
            return hits.setdefault(
                int(video.id),
                {
                    "video_id": int(video.id),
                    "title": video.title,
                    "description": video.description,
                    "folder_id": video.folder_id,
                    "folder_name": folder_names.get(video.folder_id) if video.folder_id is not None else None,
                    "duration_seconds": video.duration_seconds,
                    "match_types": [],
                    "score": 0.0,
                    "excerpts": [],
                },
            )

        for video in candidates:
            for kind, text in (("title", video.title), ("description", video.description)):
                score = _keyword_score(text, phrase, tokens)
                if score > 0:
                    hit = _hit(video)
                    hit["match_types"].append(kind)
                    hit["score"] = max(hit["score"], score)

        semantic_available = True
        if candidates:
            sources, video_ids = _source_keys_for_videos(candidates)
            try:
                gateway = await self._gateway()
                chunks = await gateway.search(
                    query=query,
                    top_k=min(max(limit * 3, 10), 60),
                    max_per_source=2,
                    allowed_sources=sources,
                    allowed_video_ids=video_ids,
                )
            except _GatewayError as exc:
                logger.warning("Library search: transcript index unavailable (%s); using title/description only.", exc)
                chunks, semantic_available = [], False
            for chunk in chunks:
                video = by_id.get(chunk.video_id) if chunk.video_id is not None else None
                if video is None:  # defence in depth: never surface a chunk outside the allowed set
                    continue
                hit = _hit(video)
                if "transcript" not in hit["match_types"]:
                    hit["match_types"].append("transcript")
                hit["score"] = max(hit["score"], chunk.relevance_score)
                hit["excerpts"].append(
                    {
                        "text": chunk.text[:_EXCERPT_CHARS],
                        "start_seconds": chunk.start_seconds,
                        "end_seconds": chunk.end_seconds,
                        "score": chunk.relevance_score,
                    }
                )

        ordered = sorted(hits.values(), key=lambda h: (-h["score"], h["title"].lower()))[:limit]
        for hit in ordered:
            hit["match_type"] = "+".join(hit.pop("match_types"))
            hit["excerpts"].sort(key=lambda e: -e["score"])

        self._complete_operation("search_library", started_at)
        return ServiceResult.ok(
            {"results": ordered, "semantic_available": semantic_available}, started_at=started_at
        )

    async def list_conversations(
        self,
        *,
        current_user: Optional[User] = None,
        visitor_session_hash: Optional[str] = None,
        video_id: Optional[int] = None,
        limit: int = 50,
    ) -> ServiceResult[list[ChatConversation]]:
        started_at = self._start_operation("list_conversations")
        is_owner = self._is_owner(current_user)
        if not is_owner and not visitor_session_hash:
            self._complete_operation("list_conversations", started_at)
            return ServiceResult.ok([], started_at=started_at)

        async with UnitOfWork(self._session_factory) as uow:
            conv_repo = uow.repository(ConversationRepository, ChatConversation)
            if is_owner:
                convs = await conv_repo.list_for_owner(current_user.id, video_id=video_id, limit=limit)  # type: ignore[union-attr]
            else:
                convs = await conv_repo.list_for_visitor(visitor_session_hash, video_id=video_id, limit=limit)  # type: ignore[arg-type]

        self._complete_operation("list_conversations", started_at)
        return ServiceResult.ok(convs, started_at=started_at)

    async def get_conversation(
        self,
        *,
        conversation_id: int,
        current_user: Optional[User] = None,
        visitor_session_hash: Optional[str] = None,
    ) -> ServiceResult[tuple[ChatConversation, list[ChatMessage]]]:
        started_at = self._start_operation("get_conversation")
        is_owner = self._is_owner(current_user)
        if not is_owner and not visitor_session_hash:
            raise ResourceNotFound(
                f"Conversation id={conversation_id} not found.",
                service_name=self.name,
                resource_id=conversation_id,
            )

        async with UnitOfWork(self._session_factory) as uow:
            conv_repo = uow.repository(ConversationRepository, ChatConversation)
            msg_repo = uow.repository(ChatMessageRepository, ChatMessage)
            conv = await conv_repo.get_by_id(conversation_id)
            if conv is None:
                raise ResourceNotFound(
                    f"Conversation id={conversation_id} not found.",
                    service_name=self.name,
                    resource_id=conversation_id,
                )
            if is_owner:
                if conv.owner_user_id != current_user.id:  # type: ignore[union-attr]
                    raise ResourceNotFound(
                        f"Conversation id={conversation_id} not found.",
                        service_name=self.name,
                        resource_id=conversation_id,
                    )
            else:
                if conv.owner_user_id is not None or conv.visitor_session_hash != visitor_session_hash:
                    raise ResourceNotFound(
                        f"Conversation id={conversation_id} not found.",
                        service_name=self.name,
                        resource_id=conversation_id,
                    )
            messages = await msg_repo.list_for_conversation(conversation_id, limit=200)

        self._complete_operation("get_conversation", started_at)
        return ServiceResult.ok((conv, messages), started_at=started_at)

    async def evidence(
        self,
        *,
        query: str,
        video_id: Optional[int] = None,
        top_k: Optional[int] = None,
        current_user: Optional[User] = None,
    ) -> ServiceResult[tuple[RetrievedChunk, ...]]:
        started_at = self._start_operation("evidence")
        outcome = await self.retrieve(query=query, video_id=video_id, top_k=top_k, current_user=current_user)
        result_data, _ = outcome.data  # type: ignore[misc]
        self._complete_operation("evidence", started_at)
        return ServiceResult.ok(result_data.chunks, started_at=started_at)

    async def context(
        self,
        *,
        query: str,
        video_id: Optional[int] = None,
        top_k: Optional[int] = None,
        current_user: Optional[User] = None,
    ) -> ServiceResult[str]:
        started_at = self._start_operation("context")
        outcome = await self.retrieve(query=query, video_id=video_id, top_k=top_k, current_user=current_user)
        result_data, _ = outcome.data  # type: ignore[misc]
        flattened = _CONTEXT_SEPARATOR.join(chunk.text for chunk in result_data.chunks)
        self._complete_operation("context", started_at)
        return ServiceResult.ok(flattened, started_at=started_at)

    async def get_available_sources(self, current_user: Optional[User] = None) -> ServiceResult[list[dict[str, Any]]]:
        started_at = self._start_operation("get_available_sources")
        allowed_sources, allowed_video_ids, _ = await self._resolve_authorization(
            current_user=current_user,
            video_id=None,
        )
        try:
            gateway = await self._gateway()
            sources = await gateway.get_available_sources(
                allowed_sources=allowed_sources,
                allowed_video_ids=allowed_video_ids,
            )
        except _GatewayError as exc:
            self._fail_operation("get_available_sources", started_at, exc)
            raise ExecutionError(f"Failed to get available sources: {exc}", service_name=self.name) from exc

        self._complete_operation("get_available_sources", started_at)
        return ServiceResult.ok(sources, started_at=started_at)
