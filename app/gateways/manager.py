"""Singleton gateway manager.

``GatewayManager`` is the single runtime object the rest of the
application (the future Service Layer) asks for "the transcription
gateway" / "the retrieval gateway" / etc. It is responsible for
lazy-loading, initializing once, and caching gateway instances built
by :mod:`app.gateways.factory`. It contains no legacy-module logic of
its own.

Mirrors ``app.providers.provider_manager.ProviderManager`` in
lifecycle style, generalized from a single cached provider to one
cached instance per :class:`~app.gateways.types.GatewayType`, since
there are seven independent gateways rather than one interchangeable
provider slot.
"""

from __future__ import annotations

import asyncio
import logging
from typing import ClassVar, Optional

from app.config import Settings
from app.gateways.base import BaseGateway
from app.gateways.exceptions import GatewayNotInitializedError
from app.gateways.factory import create_gateway
from app.gateways.types import GatewayHealth, GatewayHealthStatus, GatewayType

logger = logging.getLogger(__name__)


class GatewayManager:
    """Lazily builds, initializes, and caches gateway instances.

    Only one instance of this class exists per process, obtained via
    :meth:`get_instance` (or the module-level
    :func:`get_gateway_manager` helper). Direct instantiation is not
    supported.
    """

    _instance: ClassVar[Optional["GatewayManager"]] = None
    _instance_lock: ClassVar[asyncio.Lock] = asyncio.Lock()

    def __init__(self) -> None:
        """Initialize empty internal state.

        Raises:
            RuntimeError: If called directly instead of through
                :meth:`get_instance`.
        """
        if GatewayManager._instance is not None:
            raise RuntimeError(
                "GatewayManager is a singleton; use "
                "GatewayManager.get_instance() instead of instantiating "
                "it directly."
            )
        self._gateways: dict[GatewayType, BaseGateway] = {}
        self._init_locks: dict[GatewayType, asyncio.Lock] = {
            gateway_type: asyncio.Lock() for gateway_type in GatewayType
        }

    @classmethod
    async def get_instance(cls) -> "GatewayManager":
        """Return the process-wide singleton instance, creating it if needed.

        Returns:
            The shared :class:`GatewayManager` instance.
        """
        if cls._instance is not None:
            return cls._instance

        async with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
        return cls._instance

    async def get_gateway(
        self,
        gateway_type: GatewayType,
        *,
        settings: Optional[Settings] = None,
    ) -> BaseGateway:
        """Return the active gateway for ``gateway_type``, initializing it if needed.

        The gateway is constructed via
        :func:`app.gateways.factory.create_gateway` on first access
        and cached for the lifetime of the process.

        Args:
            gateway_type: Which gateway to return.
            settings: Optional settings instance forwarded to the
                factory on first construction. Ignored on subsequent
                calls once the gateway is already cached.

        Returns:
            The initialized, ready-to-use gateway for ``gateway_type``.

        Raises:
            UnsupportedGatewayError: If ``gateway_type`` has no
                registered gateway class.
            GatewayInitializationError: If construction succeeds but
                initialization fails.
        """
        cached = self._gateways.get(gateway_type)
        if cached is not None and cached.is_initialized:
            return cached

        async with self._init_locks[gateway_type]:
            gateway = self._gateways.get(gateway_type)
            if gateway is None:
                gateway = create_gateway(gateway_type, settings=settings)
                self._gateways[gateway_type] = gateway
            if not gateway.is_initialized:
                logger.info("Initializing gateway: %s", gateway_type.value)
                await gateway.initialize()
        return gateway

    def get_cached_gateway(self, gateway_type: GatewayType) -> BaseGateway:
        """Return an already-initialized gateway without triggering initialization.

        Args:
            gateway_type: Which gateway to return.

        Returns:
            The cached, initialized gateway for ``gateway_type``.

        Raises:
            GatewayNotInitializedError: If :meth:`get_gateway` has not
                been awaited for ``gateway_type`` yet.
        """
        gateway = self._gateways.get(gateway_type)
        if gateway is None or not gateway.is_initialized:
            raise GatewayNotInitializedError(
                "Gateway has not been initialized. Call "
                "'await gateway_manager.get_gateway(gateway_type)' first.",
                gateway_name=gateway_type.value,
            )
        return gateway

    async def health_check_all(self) -> dict[GatewayType, GatewayHealth]:
        """Run a health check against every currently cached gateway.

        Gateways that have never been requested (and therefore never
        constructed) are reported as
        :attr:`~app.gateways.types.GatewayHealthStatus.UNKNOWN` rather
        than being implicitly initialized as a side effect of a health
        check.

        Returns:
            Mapping of every :class:`GatewayType` to its current
            :class:`~app.gateways.types.GatewayHealth`.
        """
        results: dict[GatewayType, GatewayHealth] = {}
        for gateway_type in GatewayType:
            gateway = self._gateways.get(gateway_type)
            if gateway is None or not gateway.is_initialized:
                results[gateway_type] = GatewayHealth(
                    status=GatewayHealthStatus.UNKNOWN,
                    gateway_type=gateway_type,
                    detail="Gateway has not been initialized yet.",
                )
                continue
            try:
                results[gateway_type] = await gateway.health_check()
            except Exception as exc:  # noqa: BLE001 - normalize any failure
                logger.warning(
                    "Health check raised for gateway %s: %s",
                    gateway_type.value,
                    exc,
                )
                results[gateway_type] = GatewayHealth(
                    status=GatewayHealthStatus.UNHEALTHY,
                    gateway_type=gateway_type,
                    detail=str(exc),
                )
        return results

    async def shutdown(self) -> None:
        """Shut down and clear every cached gateway instance.

        Safe to call even if no gateway was ever initialized.
        """
        for gateway_type, lock in self._init_locks.items():
            async with lock:
                gateway = self._gateways.get(gateway_type)
                if gateway is not None and gateway.is_initialized:
                    logger.info("Shutting down gateway: %s", gateway_type.value)
                    await gateway.shutdown()
        self._gateways.clear()

    @classmethod
    def _reset_for_testing(cls) -> None:
        """Clear the singleton instance.

        Intended for use by test suites to obtain a clean
        ``GatewayManager`` between test cases. Not used by application
        code.
        """
        cls._instance = None


async def get_gateway_manager() -> GatewayManager:
    """Return the process-wide :class:`GatewayManager` singleton.

    This is the entry point the rest of the application should import
    instead of touching :class:`GatewayManager` directly.

    Returns:
        The shared :class:`GatewayManager` instance.
    """
    return await GatewayManager.get_instance()
