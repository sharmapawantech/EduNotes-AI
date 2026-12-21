"""Retrieval-augmented chat routes with strict video/session/owner isolation."""

from __future__ import annotations

import json
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.api.auth import (
    VISITOR_SESSION_COOKIE,
    create_visitor_session_token,
    hash_session_token,
    verify_visitor_session_token,
)
from app.api.dependencies import (
    get_optional_user,
    get_retrieval_service,
    get_verified_visitor_session_hash,
)
from app.api.rate_limit import rate_limit
from app.config import get_settings
from app.config.constants import UserRole
from app.database.models.user import User
from app.schemas.chat import (
    ChatHistoryEntry,
    ChatMessageResponse,
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    RetrievedChunkResponse,
)
from app.services import RetrievalService

__all__ = ["router"]

router = APIRouter(prefix="/chat", tags=["Retrieval"])


def _ensure_visitor_hash(
    request: Request,
    response: Response,
    current_user: Optional[User],
) -> Optional[str]:
    """Return None for owner (uses owner_user_id), or a verified/issued visitor session hash."""
    if current_user is not None and current_user.role == UserRole.ADMIN.value:
        return None
    settings = get_settings()
    raw = request.cookies.get(VISITOR_SESSION_COOKIE) or request.headers.get("X-Visitor-Session")
    verified = verify_visitor_session_token(raw, settings=settings)
    if not verified:
        verified = create_visitor_session_token(settings=settings)
        response.set_cookie(
            key=VISITOR_SESSION_COOKIE,
            value=verified,
            httponly=True,
            samesite="lax",
            secure=(settings.application.environment == "production"),
            max_age=60 * 60 * 24 * 30,
        )
    return hash_session_token(verified)


def _to_chat_response(result_data, conversation_id: Optional[int], video_id: Optional[int]) -> ChatResponse:  # noqa: ANN001
    return ChatResponse(
        query=result_data.query,
        expanded_query=result_data.expanded_query,
        answer=result_data.answer,
        conversation_id=conversation_id,
        video_id=video_id,
        chunks=[
            RetrievedChunkResponse(
                text=chunk.text,
                source=chunk.source,
                start_seconds=chunk.start_seconds,
                end_seconds=chunk.end_seconds,
                relevance_score=chunk.relevance_score,
                video_id=chunk.video_id,
                title=chunk.title,
            )
            for chunk in result_data.chunks
        ],
        answer_mode=result_data.answer_mode,
        unverified_timestamps=list(result_data.unverified_timestamps),
    )


def _parse_citations(raw: Optional[str]) -> list[RetrievedChunkResponse]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
        return [RetrievedChunkResponse(**item) for item in items if isinstance(item, dict)]
    except Exception:  # noqa: BLE001
        return []


@router.post(
    "",
    response_model=ChatResponse,
    summary="Ask a question about a video or published library",
    dependencies=[Depends(rate_limit("chat", limit_attr="rate_limit_chat_per_minute"))],
)
async def chat(
    payload: ChatRequest,
    request: Request,
    response: Response,
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
) -> ChatResponse:
    visitor_hash = _ensure_visitor_hash(request, response, current_user)
    result = await retrieval_service.retrieve(
        query=payload.query,
        video_id=payload.video_id,
        conversation_id=payload.conversation_id,
        top_k=payload.top_k,
        verbose=payload.verbose,
        current_user=current_user,
        visitor_session_hash=visitor_hash,
    )
    retrieval_result, conv_id = result.data  # type: ignore[misc]
    return _to_chat_response(retrieval_result, conv_id, payload.video_id)


@router.post(
    "/stream",
    summary="Ask a question (streamed NDJSON)",
    dependencies=[Depends(rate_limit("chat_stream", limit_attr="rate_limit_chat_per_minute"))],
)
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
) -> StreamingResponse:
    dummy_resp = Response()
    visitor_hash = _ensure_visitor_hash(request, dummy_resp, current_user)
    result = await retrieval_service.retrieve(
        query=payload.query,
        video_id=payload.video_id,
        conversation_id=payload.conversation_id,
        top_k=payload.top_k,
        verbose=payload.verbose,
        current_user=current_user,
        visitor_session_hash=visitor_hash,
    )
    retrieval_result, conv_id = result.data  # type: ignore[misc]
    chat_resp = _to_chat_response(retrieval_result, conv_id, payload.video_id)

    async def _event_stream():
        yield json.dumps(
            {
                "query": chat_resp.query,
                "expanded_query": chat_resp.expanded_query,
                "conversation_id": chat_resp.conversation_id,
                "video_id": chat_resp.video_id,
            }
        ) + "\n"
        yield json.dumps({"chunks": [chunk.model_dump() for chunk in chat_resp.chunks]}) + "\n"
        words = chat_resp.answer.split(" ")
        for index, word in enumerate(words):
            delta = word if index == 0 else f" {word}"
            yield json.dumps({"answer_delta": delta}) + "\n"
        yield json.dumps(
            {
                "done": True,
                "answer_mode": chat_resp.answer_mode,
                "unverified_timestamps": chat_resp.unverified_timestamps,
            }
        ) + "\n"

    stream_resp = StreamingResponse(_event_stream(), media_type="application/x-ndjson")
    set_cookie = dummy_resp.headers.get("set-cookie")
    if set_cookie:
        stream_resp.headers.append("set-cookie", set_cookie)
    return stream_resp


@router.get(
    "/conversations",
    response_model=list[ConversationSummaryResponse],
    summary="List conversations scoped strictly to owner or verified visitor session",
)
async def list_conversations(
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
    visitor_hash: Annotated[Optional[str], Depends(get_verified_visitor_session_hash)],
    video_id: Annotated[Optional[int], Query(ge=1)] = None,
) -> list[ConversationSummaryResponse]:
    result = await retrieval_service.list_conversations(
        current_user=current_user,
        visitor_session_hash=visitor_hash,
        video_id=video_id,
    )
    return [
        ConversationSummaryResponse(
            id=c.id,
            video_id=c.video_id,
            title=c.title,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in (result.data or [])
    ]


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Fetch one isolated conversation with messages",
)
async def get_conversation(
    conversation_id: int,
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
    visitor_hash: Annotated[Optional[str], Depends(get_verified_visitor_session_hash)],
) -> ConversationDetailResponse:
    result = await retrieval_service.get_conversation(
        conversation_id=conversation_id,
        current_user=current_user,
        visitor_session_hash=visitor_hash,
    )
    conv, messages = result.data  # type: ignore[misc]
    return ConversationDetailResponse(
        id=conv.id,
        video_id=conv.video_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[
            ChatMessageResponse(
                id=m.id,
                role=m.role,
                content=m.content,
                citations=_parse_citations(m.citations_json),
                created_at=m.created_at,
            )
            for m in messages
        ],
    )


@router.get(
    "/history",
    response_model=list[ChatHistoryEntry],
    summary="Fetch recent chat exchanges scoped to caller identity",
)
async def chat_history(
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
    visitor_hash: Annotated[Optional[str], Depends(get_verified_visitor_session_hash)],
    video_id: Annotated[Optional[int], Query(ge=1)] = None,
) -> list[ChatHistoryEntry]:
    result = await retrieval_service.list_conversations(
        current_user=current_user,
        visitor_session_hash=visitor_hash,
        video_id=video_id,
        limit=10,
    )
    entries: list[ChatHistoryEntry] = []
    for conv in result.data or []:
        detail = await retrieval_service.get_conversation(
            conversation_id=conv.id,
            current_user=current_user,
            visitor_session_hash=visitor_hash,
        )
        _, msgs = detail.data  # type: ignore[misc]
        pending_q: Optional[str] = None
        for m in msgs:
            if m.role == "user":
                pending_q = m.content
            elif m.role == "assistant" and pending_q is not None:
                entries.append(
                    ChatHistoryEntry(
                        query=pending_q,
                        answer=m.content,
                        created_at=m.created_at.isoformat(),
                        video_id=conv.video_id,
                        conversation_id=conv.id,
                    )
                )
                pending_q = None
    return entries


@router.get(
    "/days",
    response_model=list[dict],
    summary="List available RAG sources filtered by authorization",
)
async def get_rag_days(
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
) -> list[dict]:
    result = await retrieval_service.get_available_sources(current_user=current_user)
    return result.data or []
