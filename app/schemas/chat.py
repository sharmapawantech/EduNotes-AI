"""Retrieval / chat (RAG) request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

__all__ = [
    "ChatRequest",
    "RetrievedChunkResponse",
    "ChatResponse",
    "ChatHistoryEntry",
    "ConversationSummaryResponse",
    "ChatMessageResponse",
    "ConversationDetailResponse",
]


class ChatRequest(BaseModel):
    """A natural-language question scoped to a video or published library."""

    query: str = Field(min_length=1, max_length=2000, description="The question to answer.")
    video_id: Optional[int] = Field(default=None, ge=1, description="Restrict retrieval strictly to this video.")
    conversation_id: Optional[int] = Field(default=None, ge=1, description="Continue an existing conversation.")
    top_k: int | None = Field(default=None, ge=1, le=20, description="Number of context chunks to retrieve.")
    verbose: bool = Field(default=False)


class RetrievedChunkResponse(BaseModel):
    """A single supporting context chunk with timestamp citation metadata."""

    text: str
    source: str
    start_seconds: float
    end_seconds: float
    relevance_score: float
    video_id: Optional[int] = None
    title: Optional[str] = None


class ChatResponse(BaseModel):
    """Answer to a retrieval-augmented question."""

    query: str
    expanded_query: str
    answer: str
    chunks: list[RetrievedChunkResponse]
    conversation_id: Optional[int] = None
    video_id: Optional[int] = None
    answer_mode: str = Field(
        default="generated",
        description="generated | excerpt (no LLM answer available) | no_context (nothing relevant found).",
    )
    unverified_timestamps: list[str] = Field(
        default_factory=list,
        description="Timestamps cited in the answer that no retrieved source chunk covers.",
    )


class ChatHistoryEntry(BaseModel):
    """Flat representation of a past chat exchange."""

    query: str
    answer: str
    created_at: str
    video_id: Optional[int] = None
    conversation_id: Optional[int] = None


class ConversationSummaryResponse(BaseModel):
    id: int
    video_id: Optional[int] = None
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageResponse(BaseModel):
    id: int
    role: str
    content: str
    citations: list[RetrievedChunkResponse] = Field(default_factory=list)
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    id: int
    video_id: Optional[int] = None
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessageResponse]
