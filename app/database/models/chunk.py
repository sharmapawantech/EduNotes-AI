"""``Chunk`` ORM model.

Stores service-layer metadata about the text segments a transcript was
split into for embedding. Mirrors the merged-chunk shape
:class:`~app.gateways.embeddings.EmbeddingsGateway` builds its FAISS
index from, so a chunk row can be correlated back to a
:class:`~app.gateways.types.RetrievedChunk` returned by
:class:`~app.gateways.retrieval.RetrievalGateway`.
"""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

__all__ = ["Chunk"]


class Chunk(Base):
    """A single indexed text segment of a video's transcript.

    Attributes:
        id: Primary key.
        video_id: Primary key of the owning :class:`~app.database.models.video.Video`.
        chunk_index: 0-indexed position of this chunk within its
            video's transcript.
        text: The chunk's merged transcript text.
        start_seconds: Start offset of the chunk within its source
            video, if known.
        end_seconds: End offset of the chunk within its source video,
            if known.
    """

    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    start_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
