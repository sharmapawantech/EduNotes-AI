"""Retrieval gateway — wraps the legacy ``retrieval.py`` module with strict
video/source-level filtering, FAISS index alignment safety, low-relevance
handling, and follow-up conversation context.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.gateways.base import BaseGateway
from app.gateways.exceptions import (
    GatewayExecutionError,
    GatewayInitializationError,
    GatewayValidationError,
    LegacyModuleError,
)
from app.gateways.types import (
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
    RetrievedChunk,
    RetrievalResult,
)

logger = logging.getLogger(__name__)


def _format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds or 0))
    hours = total // 3600
    mins = (total % 3600) // 60
    secs = total % 60
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _source_matches(
    meta: dict[str, Any],
    *,
    allowed_sources: Optional[list[str]],
    allowed_video_ids: Optional[set[int]],
) -> bool:
    """Return True only if ``meta`` is strictly authorized.

    Matching is EXACT. When the chunk carries a ``video_id`` that id is
    authoritative (it is compared against ``allowed_video_ids``); only
    chunks without one (legacy day-folder content) are matched by exact
    source file stem. A substring test would let ``video_1`` match
    ``video_10`` and leak unpublished content into a published video's
    results.
    """
    if allowed_video_ids is None and allowed_sources is None:
        return True

    meta_vid = meta.get("video_id")
    if meta_vid is not None and allowed_video_ids is not None:
        try:
            return int(meta_vid) in allowed_video_ids
        except (TypeError, ValueError):
            return False

    if allowed_sources:
        source_stem = Path(str(meta.get("source") or "")).stem
        return bool(source_stem) and source_stem in set(allowed_sources)
    return False


_TIMESTAMP_RE = re.compile(r"[\[(]\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s*[\])]")
_TIMESTAMP_TOLERANCE_SECONDS = 5.0


def _timestamp_to_seconds(value: str) -> float:
    parts = [int(p) for p in value.split(":")]
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + part
    return float(seconds)


def find_unverified_timestamps(answer: str, chunks: list[RetrievedChunk] | tuple[RetrievedChunk, ...]) -> tuple[str, ...]:
    """Timestamps cited as ``[mm:ss]`` / ``(mm:ss)`` that no retrieved chunk covers.

    A cited timestamp counts as verified only if it falls inside the time
    range of at least one retrieved chunk (+/- a small tolerance). The
    result lets callers flag possibly fabricated citations instead of
    presenting every timestamp the model wrote as trustworthy.
    """
    unverified: list[str] = []
    for match in _TIMESTAMP_RE.finditer(answer or ""):
        text = match.group(1)
        try:
            at = _timestamp_to_seconds(text)
        except ValueError:
            continue
        covered = any(
            c.start_seconds - _TIMESTAMP_TOLERANCE_SECONDS <= at <= c.end_seconds + _TIMESTAMP_TOLERANCE_SECONDS
            for c in chunks
        )
        if not covered and text not in unverified:
            unverified.append(text)
    return tuple(unverified)


class RetrievalGateway(BaseGateway[RetrievalResult]):
    """Gateway wrapping Groq + FAISS retrieval-augmented answering."""

    def __init__(self, *, default_top_k: int = 5) -> None:
        super().__init__(gateway_type=GatewayType.RETRIEVAL)
        self.default_top_k = default_top_k
        self._legacy_module: Any = None
        self._embed_model: Any = None
        self._index: Any = None
        self._metadata: list[dict[str, Any]] = []
        self._groq_client: Any = None
        self._groq_model: str = "llama-3.3-70b-versatile"
        self._low_relevance_threshold: float = 0.25

    def _resolve_index_paths(self) -> tuple[Path, Path]:
        from app.config import get_settings

        settings = get_settings()
        configured_dir = Path(settings.pipeline.faiss_index_dir)
        legacy_dir = Path(__file__).resolve().parents[2] / "legacy_ai" / "faiss_index"
        if (configured_dir / "video_index.faiss").exists() and (configured_dir / "metadata.json").exists():
            return configured_dir / "video_index.faiss", configured_dir / "metadata.json"
        if (legacy_dir / "video_index.faiss").exists() and (legacy_dir / "metadata.json").exists():
            return legacy_dir / "video_index.faiss", legacy_dir / "metadata.json"
        return configured_dir / "video_index.faiss", configured_dir / "metadata.json"

    async def initialize(self) -> None:
        """Load embedding model, FAISS index (if present), metadata, and Groq client."""
        from app.config import get_settings

        settings = get_settings()
        self._groq_model = settings.llm.model
        self._low_relevance_threshold = settings.pipeline.low_relevance_threshold

        try:
            from legacy_ai import retrieval as legacy_retrieval
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'retrieval' module.",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._legacy_module = legacy_retrieval
        await self.reload_index()

        api_key = settings.llm.api_key.get_secret_value()
        if api_key and "replace-with" not in api_key:
            try:
                from groq import Groq

                self._groq_client = Groq(
                    api_key=api_key,
                    timeout=float(settings.llm.request_timeout_seconds),
                    max_retries=int(settings.llm.max_retries),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Groq client could not be initialized: %s", exc)
                self._groq_client = None

        self._initialized = True
        total_vectors = self._index.ntotal if self._index is not None else 0
        logger.info("RetrievalGateway initialized (%d chunks indexed).", total_vectors)

    async def reload_index(self) -> None:
        """Reload FAISS index and metadata from disk (non-fatal if no index exists yet)."""
        import faiss

        index_path, metadata_path = self._resolve_index_paths()
        if not index_path.exists() or not metadata_path.exists():
            self._index = None
            self._metadata = []
            logger.info("FAISS index not found yet at %s; starting with empty index.", index_path)
            return

        def _load_sync() -> tuple[Any, list[dict[str, Any]]]:
            idx = faiss.read_index(str(index_path))
            with metadata_path.open("r", encoding="utf-8") as handle:
                meta = json.load(handle)
            return idx, meta

        try:
            self._index, self._metadata = await asyncio.to_thread(_load_sync)
            logger.info("Reloaded FAISS index (%d vectors) from %s.", self._index.ntotal, index_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to reload FAISS index from %s: %s", index_path, exc)
            self._index = None
            self._metadata = []

    def _ensure_embed_model(self) -> Any:
        if self._embed_model is None:
            self._embed_model = self._legacy_module.load_embed_model()
        return self._embed_model

    async def validate(self, **kwargs: Any) -> None:
        query = kwargs.get("query")
        if not query or not str(query).strip():
            raise GatewayValidationError("query must be a non-empty string.", gateway_name=self.gateway_type.value)
        top_k = kwargs.get("top_k")
        if top_k is not None and (not isinstance(top_k, int) or top_k < 1):
            raise GatewayValidationError("top_k must be a positive integer.", gateway_name=self.gateway_type.value)

    async def execute(self, **kwargs: Any) -> RetrievalResult:
        return await self.retrieve(**kwargs)

    def _search_filtered_sync(
        self,
        *,
        query: str,
        top_k: int,
        allowed_sources: Optional[list[str]],
        allowed_video_ids: Optional[set[int]],
        allow_multiple_per_source: bool,
        max_per_source: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Search global FAISS index and filter results by authorized metadata WITHOUT shifting indices.

        ``max_per_source`` (optional) caps how many chunks of one source are
        returned (used by library search to spread results across videos).
        The returned ``score`` is the true cosine similarity between the
        query and the stored vector, so the low-relevance threshold means
        the same thing for every embedding model.
        """
        if self._index is None or not self._metadata or self._index.ntotal == 0:
            return []

        embed_model = self._ensure_embed_model()
        query_vec = embed_model.encode([query], convert_to_numpy=True).astype(np.float32)

        # Over-fetch enough candidates so post-filtering preserves recall while keeping index alignment exact
        search_k = self._index.ntotal if (allowed_video_ids is not None or allowed_sources is not None) else min(top_k * 4, self._index.ntotal)
        search_k = max(1, min(search_k, self._index.ntotal))
        distances, indices = self._index.search(query_vec, search_k)

        results: list[dict[str, Any]] = []
        seen_sources: set[str] = set()
        per_source_counts: dict[str, int] = {}

        for dist, idx in zip(distances[0], indices[0]):
            if idx < 0 or idx >= len(self._metadata):
                continue
            meta = self._metadata[idx]
            if not _source_matches(
                meta,
                allowed_sources=allowed_sources,
                allowed_video_ids=allowed_video_ids,
            ):
                continue

            source = str(meta.get("source") or "unknown")
            if not allow_multiple_per_source:
                if source in seen_sources:
                    continue
                seen_sources.add(source)

            if max_per_source is not None:
                if per_source_counts.get(source, 0) >= max_per_source:
                    continue
                per_source_counts[source] = per_source_counts.get(source, 0) + 1

            score = self._cosine_score(query_vec, int(idx), float(dist))
            results.append(
                {
                    "text": str(meta.get("text") or ""),
                    "source": source,
                    "video_id": meta.get("video_id"),
                    "title": meta.get("title"),
                    "start": float(meta.get("start") or 0.0),
                    "end": float(meta.get("end") or 0.0),
                    "score": score,
                }
            )
            if len(results) >= top_k:
                break

        return results

    def _cosine_score(self, query_vec: Any, idx: int, dist: float) -> float:
        """Cosine similarity of the query and stored vector ``idx`` in ``[0, 1]``.

        FAISS ``IndexFlatL2`` returns squared L2 distances, whose scale
        depends on whether the embedding model normalizes its vectors.
        Reading the stored vector back makes the score model-independent.
        Falls back to a distance-based score if the index cannot
        reconstruct vectors.
        """
        try:
            stored = self._index.reconstruct(idx)
            query = query_vec[0]
            denom = float(np.linalg.norm(query) * np.linalg.norm(stored))
            if denom <= 0.0:
                return 0.0
            return round(max(0.0, min(1.0, float(np.dot(query, stored) / denom))), 4)
        except Exception:  # noqa: BLE001 - e.g. non-flat index types
            return round(float(1.0 / (1.0 + dist)), 4)

    def _expand_query_sync(
        self,
        query: str,
        *,
        video_title: Optional[str],
        conversation_history: Optional[list[dict[str, str]]],
    ) -> str:
        if self._groq_client is None:
            return query
        history_text = ""
        if conversation_history:
            recent = conversation_history[-4:]
            history_text = "\n".join(f"{m['role']}: {m['content'][:250]}" for m in recent)
        context_line = f'Video title: "{video_title}"\n' if video_title else ""
        history_block = f"Recent conversation:\n{history_text}\n" if history_text else ""
        prompt = (
            "Rewrite the learner's question into one concise semantic search query "
            "for finding the exact passage in educational video transcripts. "
            "Return ONLY the search query on one line, with no quotes or preamble.\n\n"
            f"{context_line}{history_block}"
            f"Question: {query}\n"
            "Search query:"
        )
        try:
            response = self._groq_client.chat.completions.create(
                model=self._groq_model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=60,
                temperature=0.1,
            )
            expanded = (response.choices[0].message.content or "").strip().strip('"').strip("'")
            return expanded or query
        except Exception as exc:  # noqa: BLE001
            logger.warning("Query expansion failed; using original query: %s", exc)
            return query

    def _generate_answer_sync(
        self,
        *,
        query: str,
        chunks: list[dict[str, Any]],
        video_title: Optional[str],
        conversation_history: Optional[list[dict[str, str]]],
    ) -> str:
        if not chunks:
            return "I couldn't find relevant content in the available video transcript to answer that question."
        if self._groq_client is None:
            best = chunks[0]
            ts = _format_timestamp(best["start"])
            return (
                f"Here is the most relevant excerpt from the transcript (at {ts}):\n\n"
                f"{best['text'][:600]}"
            )

        context_parts = []
        for idx, chunk in enumerate(chunks, start=1):
            label = chunk.get("title") or video_title or Path(str(chunk.get("source") or "")).stem
            ts = f"{_format_timestamp(chunk['start'])} - {_format_timestamp(chunk['end'])}"
            context_parts.append(f"[Source {idx}] {label} ({ts})\n{chunk['text']}")
        context = "\n\n".join(context_parts)

        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "You are EduNotes AI, a grounded video-learning assistant. "
                    "Answer using ONLY the transcript excerpts provided. "
                    "If the excerpts do not contain enough information, say so plainly and do not guess. "
                    "Cite the timestamp of each claim in square brackets, e.g. [02:14], and use ONLY timestamps "
                    "that appear in the excerpt headers - never invent one. "
                    "When excerpts come from several videos, name the video each claim comes from. "
                    "If you add general background that is NOT in the excerpts, put it in a separate final "
                    "paragraph that starts with 'General background (not from the video):'."
                ),
            }
        ]
        if conversation_history:
            for msg in conversation_history[-6:]:
                role = "assistant" if msg.get("role") == "assistant" else "user"
                messages.append({"role": role, "content": str(msg.get("content") or "")[:600]})

        messages.append(
            {
                "role": "user",
                "content": (
                    f"Transcript excerpts:\n{context}\n\n"
                    f"Question: {query}\n\n"
                    "Answer concisely based strictly on the excerpts above."
                ),
            }
        )

        response = self._groq_client.chat.completions.create(
            model=self._groq_model,
            messages=messages,
            max_tokens=500,
            temperature=0.3,
        )
        return (response.choices[0].message.content or "").strip()

    async def retrieve(
        self,
        *,
        query: str,
        top_k: int | None = None,
        verbose: bool = False,
        allowed_sources: list[str] | None = None,
        allowed_video_ids: set[int] | None = None,
        allow_multiple_per_source: bool = False,
        video_title: Optional[str] = None,
        conversation_history: Optional[list[dict[str, str]]] = None,
    ) -> RetrievalResult:
        """Run RAG with strict video/source isolation and low-relevance protection."""
        self._ensure_initialized()
        resolved_top_k = top_k if top_k is not None else self.default_top_k
        await self.validate(query=query, top_k=resolved_top_k)

        # CRITICAL: An explicit empty list/set means ZERO authorized sources (never "allow all"!)
        if self._nothing_authorized(allowed_sources, allowed_video_ids):
            return RetrievalResult(
                query=query,
                expanded_query=query,
                answer="No authorized video content is available for this query.",
                chunks=(),
                answer_mode="no_context",
            )

        try:
            expanded_query = await asyncio.to_thread(
                self._expand_query_sync,
                query,
                video_title=video_title,
                conversation_history=conversation_history,
            )
            raw_chunks = await asyncio.to_thread(
                self._search_filtered_sync,
                query=expanded_query,
                top_k=resolved_top_k,
                allowed_sources=allowed_sources,
                allowed_video_ids=allowed_video_ids,
                allow_multiple_per_source=allow_multiple_per_source,
            )
        except Exception as exc:  # noqa: BLE001
            raise LegacyModuleError(
                f"Retrieval engine failed: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        # Filter low-relevance matches so we don't hallucinate from unrelated segments
        relevant_chunks = [c for c in raw_chunks if c["score"] >= self._low_relevance_threshold]
        if not relevant_chunks:
            return RetrievalResult(
                query=query,
                expanded_query=expanded_query,
                answer="I couldn't find a closely matching section in the transcript to answer that reliably. Try rephrasing your question or asking about a topic covered in the video.",
                chunks=(),
                answer_mode="no_context",
            )

        answer_mode = "generated" if self._groq_client is not None else "excerpt"
        try:
            answer = await asyncio.to_thread(
                self._generate_answer_sync,
                query=query,
                chunks=relevant_chunks,
                video_title=video_title,
                conversation_history=conversation_history,
            )
            if not answer:
                raise ValueError("empty answer from the language model")
        except Exception as exc:  # noqa: BLE001 - provider error/timeout: degrade, never fail the request
            logger.warning("LLM answer generation failed; returning the best excerpt instead: %s", exc)
            best = relevant_chunks[0]
            answer = (
                "The AI tutor is temporarily unavailable, so here is the most relevant excerpt "
                f"from the transcript (at {_format_timestamp(best['start'])}):\n\n{best['text'][:600]}"
            )
            answer_mode = "excerpt"

        if verbose and relevant_chunks:
            logger.info(
                "Retrieval - original=%r expanded=%r top_match=%r score=%s",
                query,
                expanded_query,
                relevant_chunks[0].get("source"),
                relevant_chunks[0].get("score"),
            )

        return self._normalize(query, expanded_query, answer, relevant_chunks, answer_mode)

    @staticmethod
    def _nothing_authorized(allowed_sources: Optional[list[str]], allowed_video_ids: Optional[set[int]]) -> bool:
        """True when an explicit empty allow-list means the caller may see nothing."""
        if allowed_sources is None and allowed_video_ids is None:
            return False
        sources_empty = allowed_sources is None or len(allowed_sources) == 0
        ids_empty = allowed_video_ids is None or len(allowed_video_ids) == 0
        return sources_empty and ids_empty

    async def search(
        self,
        *,
        query: str,
        top_k: int = 10,
        max_per_source: int = 2,
        allowed_sources: list[str] | None = None,
        allowed_video_ids: set[int] | None = None,
    ) -> list[RetrievedChunk]:
        """Semantic search over the shared index WITHOUT calling the LLM.

        Reuses the same index, filters and relevance threshold as
        :meth:`retrieve`, so library search cannot see anything the AI
        tutor could not. No query expansion is performed (no provider cost).

        Returns:
            Relevant chunks ordered by relevance, at most ``max_per_source``
            per video, each carrying its ``video_id`` and ``title``.
        """
        self._ensure_initialized()
        await self.validate(query=query, top_k=top_k)
        if self._nothing_authorized(allowed_sources, allowed_video_ids):
            return []
        try:
            raw = await asyncio.to_thread(
                self._search_filtered_sync,
                query=query,
                top_k=top_k,
                allowed_sources=allowed_sources,
                allowed_video_ids=allowed_video_ids,
                allow_multiple_per_source=True,
                max_per_source=max_per_source,
            )
        except Exception as exc:  # noqa: BLE001
            raise LegacyModuleError(
                f"Library search failed: {exc}", gateway_name=self.gateway_type.value
            ) from exc
        relevant = [c for c in raw if c["score"] >= self._low_relevance_threshold]
        return list(self._to_chunks(relevant))

    @staticmethod
    def _to_chunks(raw_chunks: list[dict[str, Any]]) -> tuple[RetrievedChunk, ...]:
        try:
            return tuple(
                RetrievedChunk(
                    text=str(chunk["text"]),
                    source=str(chunk["source"]),
                    start_seconds=float(chunk["start"]),
                    end_seconds=float(chunk["end"]),
                    relevance_score=float(chunk["score"]),
                    video_id=int(chunk["video_id"]) if chunk.get("video_id") is not None else None,
                    title=str(chunk["title"]) if chunk.get("title") else None,
                )
                for chunk in raw_chunks
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayExecutionError(
                f"Retrieval engine returned an unexpected chunk shape: {exc}",
                gateway_name="retrieval",
            ) from exc

    def _normalize(
        self,
        query: str,
        expanded_query: str,
        answer: str,
        raw_chunks: list[dict[str, Any]],
        answer_mode: str = "generated",
    ) -> RetrievalResult:
        chunks = self._to_chunks(raw_chunks)
        unverified = find_unverified_timestamps(answer, chunks) if answer_mode == "generated" else ()
        return RetrievalResult(
            query=query,
            expanded_query=expanded_query,
            answer=answer,
            chunks=chunks,
            answer_mode=answer_mode,
            unverified_timestamps=unverified,
        )

    async def health_check(self) -> GatewayHealth:
        if not self._initialized:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        if self._index is None or self._index.ntotal == 0:
            return GatewayHealth(
                status=GatewayHealthStatus.DEGRADED,
                gateway_type=self.gateway_type,
                detail="FAISS index is empty; upload and process a video to index it.",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
            detail=f"{self._index.ntotal} chunks indexed.",
        )

    async def get_available_sources(
        self,
        allowed_sources: list[str] | None = None,
        allowed_video_ids: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_initialized()
        if not self._metadata:
            return []
        if allowed_sources is not None and len(allowed_sources) == 0 and not allowed_video_ids:
            return []
        if allowed_video_ids is not None and len(allowed_video_ids) == 0 and not allowed_sources:
            return []

        sources: dict[str, dict[str, Any]] = {}
        for chunk in self._metadata:
            if not _source_matches(chunk, allowed_sources=allowed_sources, allowed_video_ids=allowed_video_ids):
                continue
            source = str(chunk.get("source") or "unknown")
            if source not in sources:
                sources[source] = {
                    "source": source,
                    "video_id": chunk.get("video_id"),
                    "title": chunk.get("title"),
                    "chunk_count": 0,
                    "first_timestamp": chunk.get("start", 0),
                    "last_timestamp": chunk.get("end", 0),
                }
            sources[source]["chunk_count"] += 1
            sources[source]["last_timestamp"] = max(sources[source]["last_timestamp"], chunk.get("end", 0))

        return list(sources.values())

    async def shutdown(self) -> None:
        self._embed_model = None
        self._index = None
        self._metadata = []
        self._groq_client = None
        self._legacy_module = None
        self._initialized = False
        logger.info("RetrievalGateway shut down.")
