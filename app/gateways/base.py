"""Abstract base gateway interface.

``BaseGateway`` defines the contract every gateway implementation must
satisfy. It contains **interfaces only** — no legacy-module imports,
no I/O, and no domain logic. Concrete gateways
(:class:`~app.gateways.transcription.TranscriptionGateway`,
:class:`~app.gateways.embeddings.EmbeddingsGateway`, etc.) subclass
this and implement each method by delegating to their wrapped legacy
AI module.

Mirrors ``app.providers.base.BaseProvider`` and
``app.pipelines.base.BasePipeline`` in structure: the only
non-abstract behavior here is bookkeeping (storing the gateway type,
tracking whether ``initialize`` has run) so it is not re-implemented,
and therefore re-diverged, in every concrete gateway.

Generic over ``ResultT`` because — unlike providers (one
``GenerationResult`` shape) or pipelines (one ``PipelineResult``
shape) — every gateway wraps a different legacy module and therefore
normalizes to a different result type.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from app.gateways.exceptions import GatewayNotInitializedError
from app.gateways.types import GatewayHealth, GatewayType

ResultT = TypeVar("ResultT")


class BaseGateway(ABC, Generic[ResultT]):
    """Contract that every gateway implementation must satisfy.

    Attributes:
        gateway_type: Identifier of the gateway (e.g.
            ``GatewayType.TRANSCRIPTION``).
    """

    def __init__(self, *, gateway_type: GatewayType) -> None:
        """Store the identity this gateway instance was created with.

        Concrete subclasses must not perform any legacy-module
        import, model loading, client construction, or I/O here —
        that belongs in :meth:`initialize`.

        Args:
            gateway_type: Identifier of the gateway.
        """
        self.gateway_type = gateway_type
        self._initialized = False

    @property
    def is_initialized(self) -> bool:
        """Whether :meth:`initialize` has completed successfully.

        Returns:
            ``True`` once the gateway is ready to serve requests.
        """
        return self._initialized

    @abstractmethod
    async def initialize(self) -> None:
        """Prepare the gateway for use.

        Implementations perform any legacy-module import, model/index
        loading, or client construction here, converting failures into
        :class:`~app.gateways.exceptions.GatewayInitializationError`.
        Expected to set ``self._initialized = True`` upon success.
        """
        raise NotImplementedError

    @abstractmethod
    async def validate(self, **kwargs: Any) -> None:
        """Validate call-time input before it reaches the legacy module.

        This is structural/input validation only (required arguments
        present, values in range, referenced files/records exist) — it
        must not perform business validation that belongs to a future
        Service Layer.

        Args:
            **kwargs: The same keyword arguments the corresponding
                public method (e.g. ``transcribe``, ``retrieve``) was
                called with.

        Raises:
            GatewayValidationError: If validation fails.
        """
        raise NotImplementedError

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ResultT:
        """Run this gateway's primary operation and return a normalized result.

        This is the generic entry point used by
        :class:`~app.gateways.manager.GatewayManager` and by callers
        that only know a gateway's type, not its specific typed
        method. Concrete gateways also expose a specific, more
        ergonomic method (e.g. ``transcribe``) that ``execute``
        delegates to.

        Args:
            **kwargs: Operation-specific arguments; see each concrete
                gateway's specific method for its exact signature.

        Returns:
            The normalized result of the operation.

        Raises:
            GatewayValidationError: If ``validate`` rejects the input.
            GatewayExecutionError: If the underlying legacy call
                fails.
            LegacyModuleError: If the wrapped legacy module itself
                reports a failure.
        """
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> GatewayHealth:
        """Check whether this gateway is currently able to serve requests.

        Returns:
            The gateway's current health status.
        """
        raise NotImplementedError

    @abstractmethod
    async def shutdown(self) -> None:
        """Release any resources held by the gateway (models, clients, connections).

        Implementations are expected to set ``self._initialized =
        False`` upon completion. Safe to call even if
        :meth:`initialize` was never awaited.
        """
        raise NotImplementedError

    def _ensure_initialized(self) -> None:
        """Guard helper concrete gateways call at the top of every public method.

        Raises:
            GatewayNotInitializedError: If :meth:`initialize` has not
                completed successfully yet.
        """
        if not self._initialized:
            raise GatewayNotInitializedError(
                "Gateway has not been initialized. Call "
                "'await gateway.initialize()' first.",
                gateway_name=self.gateway_type.value,
            )

    def __repr__(self) -> str:
        """Return a debug-friendly representation of this gateway instance.

        Returns:
            A string identifying the gateway type and initialization
            state.
        """
        return (
            f"{self.__class__.__name__}("
            f"gateway_type={self.gateway_type!r}, "
            f"initialized={self._initialized})"
        )
