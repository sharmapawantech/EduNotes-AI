"""Embeddings gateway — wraps the legacy ``embeddings.py`` module.

Isolates the FAISS index-building engine (chunk merging, sentence
embedding, index persistence) behind a stable, async, enterprise
interface. Nothing outside this module may import ``embeddings``
directly.

``embeddings.py`` already exposes plain, side-effect-free functions
(``merge_segments``, ``build_index``) guarded by
``if __name__ == "__main__":``, so no legacy modification was
required for this gateway.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.gateways.base import BaseGateway
from app.gateways.exceptions import (
    GatewayInitializationError,
    GatewayValidationError,
    LegacyModuleError,
)
from app.gateways.types import (
    EmbeddingIndexResult,
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
)

logger = logging.getLogger(__name__)

_INDEX_FILENAME = "video_index.faiss"
_METADATA_FILENAME = "metadata.json"


class EmbeddingsGateway(BaseGateway[EmbeddingIndexResult]):
    """Gateway wrapping the legacy FAISS index-building engine.

    Attributes:
        default_chunk_size: Sentences-per-chunk used when a call does
            not specify one.
    """

    def __init__(self, *, default_chunk_size: int = 4) -> None:
        """Store construction-time defaults.

        Args:
            default_chunk_size: Default sentences-per-chunk setting.
        """
        super().__init__(gateway_type=GatewayType.EMBEDDINGS)
        self.default_chunk_size = default_chunk_size
        self._legacy_module: Any = None

    async def initialize(self) -> None:
        """Import the legacy ``embeddings`` module.

        Raises:
            GatewayInitializationError: If the legacy module cannot be
                imported.
        """
        try:
            from legacy_ai import embeddings as legacy_embeddings
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'embeddings' module. Ensure "
                "legacy_ai/embeddings.py and its dependencies "
                "(sentence-transformers, faiss-cpu, numpy) are installed and "
                "importable.",
                gateway_name=self.gateway_type.value,
            ) from exc

        for required in ("build_index", "merge_segments", "CHUNKS_DIR", "FAISS_DIR"):
            if not hasattr(legacy_embeddings, required):
                raise GatewayInitializationError(
                    f"legacy_ai.embeddings is missing expected attribute "
                    f"'{required}'.",
                    gateway_name=self.gateway_type.value,
                )

        # Keep legacy module paths and model aligned with app settings (handles .env-only local runs).
        try:
            from app.config import get_settings

            settings = get_settings()
            legacy_embeddings.FAISS_DIR = settings.pipeline.faiss_index_dir
            legacy_embeddings.MODEL_NAME = settings.embedding.model_name
        except Exception:  # noqa: BLE001 - standalone tests/CLI may omit settings
            pass

        self._legacy_module = legacy_embeddings
        self._initialized = True
        logger.info("EmbeddingsGateway initialized.")

    async def validate(self, **kwargs: Any) -> None:
        """Validate index-build input.

        Args:
            **kwargs: Expects ``chunk_size`` (optional).

        Raises:
            GatewayValidationError: If ``chunk_size`` is not a
                positive integer.
        """
        chunk_size = kwargs.get("chunk_size")
        if chunk_size is not None and (not isinstance(chunk_size, int) or chunk_size < 1):
            raise GatewayValidationError(
                "chunk_size must be a positive integer.",
                gateway_name=self.gateway_type.value,
            )

    async def execute(self, **kwargs: Any) -> EmbeddingIndexResult:
        """Generic entry point delegating to :meth:`build_index`.

        Args:
            **kwargs: Forwarded to :meth:`build_index`.

        Returns:
            The normalized index-build result.
        """
        return await self.build_index(**kwargs)

    async def build_index(self, *, chunk_size: int | None = None) -> EmbeddingIndexResult:
        """Build (or rebuild) the FAISS vector index from transcript chunks.

        Args:
            chunk_size: Sentences merged per embedded chunk. Defaults
                to :attr:`default_chunk_size`.

        Returns:
            The normalized index-build result.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If ``chunk_size`` is invalid.
            LegacyModuleError: If the legacy engine finds no chunk
                files, no valid text, or otherwise fails.
        """
        self._ensure_initialized()
        resolved_chunk_size = chunk_size if chunk_size is not None else self.default_chunk_size
        await self.validate(chunk_size=resolved_chunk_size)

        logger.info("Building embedding index (chunk_size=%s)", resolved_chunk_size)

        json_files_before = list(self._legacy_module.CHUNKS_DIR.rglob("*.json"))
        try:
            await asyncio.to_thread(
                self._legacy_module.build_index, chunk_size=resolved_chunk_size
            )
        except SystemExit as exc:
            raise LegacyModuleError(
                f"Legacy embedding engine aborted: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc
        except Exception as exc:  # noqa: BLE001 - normalize any legacy failure
            raise LegacyModuleError(
                f"Legacy embedding engine failed: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        return await asyncio.to_thread(
            self._read_index_summary,
            resolved_chunk_size,
            len(json_files_before),
        )

    def _read_index_summary(
        self, chunk_size: int, source_file_count: int
    ) -> EmbeddingIndexResult:
        """Read the index/metadata the legacy engine just wrote and normalize it.

        Args:
            chunk_size: The sentences-per-chunk setting used for this
                build.
            source_file_count: Number of source transcript files that
                were present before the build ran.

        Returns:
            The normalized index-build result.

        Raises:
            LegacyModuleError: If the expected index/metadata files
                were not produced.
        """
        faiss_dir = self._legacy_module.FAISS_DIR
        index_path = faiss_dir / _INDEX_FILENAME
        metadata_path = faiss_dir / _METADATA_FILENAME

        if not index_path.exists() or not metadata_path.exists():
            raise LegacyModuleError(
                "Legacy embedding engine did not produce the expected index "
                "artifacts.",
                gateway_name=self.gateway_type.value,
            )

        with metadata_path.open("r", encoding="utf-8") as handle:
            metadata: list[dict[str, Any]] = json.load(handle)

        vector_dimension = 0
        try:
            import faiss  # local import: only needed to read index.d

            index = faiss.read_index(str(index_path))
            vector_dimension = int(index.d)
        except Exception:  # noqa: BLE001 - dimension is best-effort metadata
            logger.warning("Could not read vector dimension from FAISS index.")

        skipped = max(source_file_count - len({m["source"] for m in metadata}), 0)

        return EmbeddingIndexResult(
            chunk_count=len(metadata),
            vector_dimension=vector_dimension,
            source_file_count=source_file_count,
            skipped_file_count=skipped,
            chunk_size_sentences=chunk_size,
            index_path=str(index_path),
            metadata_path=str(metadata_path),
        )

    async def health_check(self) -> GatewayHealth:
        """Report whether the legacy module is importable and ready.

        Returns:
            The gateway's current health status.
        """
        if not self._initialized or self._legacy_module is None:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
        )

    async def shutdown(self) -> None:
        """Release the reference to the legacy module."""
        self._legacy_module = None
        self._initialized = False
        logger.info("EmbeddingsGateway shut down.")
