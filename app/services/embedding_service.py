"""Business orchestration for the vector embedding index lifecycle.

``EmbeddingService`` coordinates calling the Gateway Layer's
:class:`~app.gateways.embeddings.EmbeddingsGateway` (which wraps the
legacy ``embeddings.py`` FAISS index-building module). The underlying
engine operates on the full corpus of available transcript chunks at
once — there is no per-video embedding step — so this service's
operations are corpus-wide, not video-scoped. It never performs
sentence embedding or vector math itself.
"""

from __future__ import annotations

from typing import Optional

from app.gateways import EmbeddingsGateway, GatewayManager, GatewayType
from app.gateways import GatewayError as _GatewayError
from app.gateways.types import EmbeddingIndexResult, GatewayHealthStatus
from app.services.base import BaseService
from app.services.exceptions import ExecutionError
from app.services.types import ServiceResult

__all__ = ["EmbeddingService"]


class EmbeddingService(BaseService):
    """Orchestrates building and verifying the corpus-wide embedding index."""

    def __init__(
        self,
        *,
        gateway_manager: GatewayManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            gateway_manager: Manager used to obtain the initialized
                :class:`~app.gateways.embeddings.EmbeddingsGateway`.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="embedding",
            description="Builds and verifies the corpus-wide vector embedding index.",
            dependencies=("gateway_manager",),
            settings=settings,
        )
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _gateway(self) -> EmbeddingsGateway:
        """Resolve the initialized embeddings gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.embeddings.EmbeddingsGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.EMBEDDINGS)
        return gateway  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def generate(self, *, chunk_size: Optional[int] = None) -> ServiceResult[EmbeddingIndexResult]:
        """Build the vector index from every currently available transcript.

        Args:
            chunk_size: Sentences merged per embedded chunk. Defaults
                to the gateway's configured default when omitted.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            index-build outcome.

        Raises:
            ExecutionError: If the embeddings gateway fails to build
                the index (e.g. no transcript chunks are available).
        """
        started_at = self._start_operation("generate")
        try:
            gateway = await self._gateway()
            result = await gateway.build_index(chunk_size=chunk_size)
        except _GatewayError as exc:
            self._fail_operation("generate", started_at, exc)
            raise ExecutionError(f"Embedding index build failed: {exc}", service_name=self.name) from exc

        self._complete_operation("generate", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def regenerate(self, *, chunk_size: Optional[int] = None) -> ServiceResult[EmbeddingIndexResult]:
        """Rebuild the vector index from scratch.

        The wrapped legacy engine always rebuilds the full index on
        every call — there is no incremental update primitive — so
        this is equivalent to :meth:`generate`, exposed separately to
        satisfy the Service Layer's explicit regenerate/generate
        contract distinction.

        Args:
            chunk_size: Sentences merged per embedded chunk.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            index-build outcome.

        Raises:
            ExecutionError: If the embeddings gateway fails to rebuild
                the index.
        """
        started_at = self._start_operation("regenerate")
        result = await self.generate(chunk_size=chunk_size)
        self._complete_operation("regenerate", started_at)
        return result

    async def delete(self) -> None:
        """Delete the current vector index.

        Not supported: the wrapped legacy ``embeddings`` module
        exposes no deletion primitive — only ``build_index``, which
        always rebuilds from the current transcripts on disk. This
        method exists to satisfy the Service Layer's documented
        contract shape and to fail loudly and clearly, rather than
        silently reaching into the gateway's private FAISS/metadata
        handles (which would break gateway encapsulation) or reporting
        a false success.

        Raises:
            ExecutionError: Always. Call :meth:`regenerate` to rebuild
                the index from the currently available transcripts,
                which functions as a full reset in practice.
        """
        started_at = self._start_operation("delete")
        exc = ExecutionError(
            "The embeddings gateway has no deletion primitive; call "
            "regenerate() to rebuild the index from scratch instead.",
            service_name=self.name,
        )
        self._fail_operation("delete", started_at, exc)
        raise exc

    async def exists(self) -> bool:
        """Verify whether a usable vector index is currently loaded.

        Returns:
            ``True`` if the embeddings gateway reports a healthy,
            initialized index.
        """
        started_at = self._start_operation("exists")
        gateway = await self._gateway()
        health = await gateway.health_check()
        found = health.status == GatewayHealthStatus.HEALTHY
        self._complete_operation("exists", started_at)
        return found
