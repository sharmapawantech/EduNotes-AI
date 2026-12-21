"""Singleton service manager.

``ServiceManager`` is the single runtime object the Routes layer (a
later phase) asks for "the video service" / "the quiz service" / etc.
It is responsible for lazily constructing (via
:func:`app.services.factory.create_service`), initializing once, and
caching service instances, plus verifying the dependency graph and
aggregating health across every service. It contains no orchestration
logic of its own — that lives entirely in the concrete services it
manages.

Mirrors ``app.gateways.manager.GatewayManager`` and
``app.pipelines.manager.PipelineManager`` in lifecycle style,
generalized from an enum-keyed cache to a string-keyed one since
services are identified by :data:`app.services.registry.SERVICE_NAMES`
rather than a closed enum.
"""

from __future__ import annotations

import asyncio
from typing import ClassVar, Optional

from app.config import Settings
from app.services.base import BaseService
from app.services.exceptions import ServiceUnavailable
from app.services.factory import create_service
from app.services.registry import SERVICE_NAMES
from app.services.types import HealthState, HealthStatus, ServiceStatus

__all__ = ["ServiceManager", "get_service_manager"]


class ServiceManager:
    """Lazily builds, initializes, and caches every service instance.

    Only one instance of this class exists per process, obtained via
    :meth:`get_instance` (or the module-level
    :func:`get_service_manager` helper). Direct instantiation is not
    supported.
    """

    _instance: ClassVar[Optional["ServiceManager"]] = None
    _instance_lock: ClassVar[asyncio.Lock] = asyncio.Lock()

    def __init__(self) -> None:
        """Initialize empty internal state.

        Raises:
            RuntimeError: If called directly instead of through
                :meth:`get_instance`.
        """
        if ServiceManager._instance is not None:
            raise RuntimeError(
                "ServiceManager is a singleton; use "
                "ServiceManager.get_instance() instead of instantiating "
                "it directly."
            )
        self._services: dict[str, BaseService] = {}
        self._init_locks: dict[str, asyncio.Lock] = {name: asyncio.Lock() for name in SERVICE_NAMES}

    @classmethod
    async def get_instance(cls) -> "ServiceManager":
        """Return the process-wide singleton instance, creating it if needed.

        Returns:
            The shared :class:`ServiceManager` instance.
        """
        if cls._instance is not None:
            return cls._instance

        async with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
        return cls._instance

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _require_cached(self, name: str) -> BaseService:
        """Look up an already-initialized, cached service instance or raise.

        Args:
            name: Canonical name of the service to look up.

        Returns:
            The cached, initialized service instance.

        Raises:
            ServiceUnavailable: If no service is cached under ``name``,
                or it is cached but not ready.
        """
        service = self._services.get(name)
        if service is None or service.status != ServiceStatus.READY:
            raise ServiceUnavailable(
                "Service has not been initialized. Call "
                "'await service_manager.get_service(name)' first.",
                service_name=name,
            )
        return service

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def get_service(self, name: str, *, settings: Optional[Settings] = None) -> BaseService:
        """Return the active service for ``name``, constructing/initializing it if needed.

        Args:
            name: Canonical service name (see
                :data:`app.services.registry.SERVICE_NAMES`).
            settings: Optional settings override forwarded to
                :func:`~app.services.factory.create_service` on first
                construction. Ignored on subsequent calls once the
                service is already cached.

        Returns:
            The initialized, ready-to-use service for ``name``.

        Raises:
            ConfigurationError: If ``name`` has no registered service
                class.
            InitializationError: If construction succeeds but
                initialization fails.
        """
        cached = self._services.get(name)
        if cached is not None and cached.status == ServiceStatus.READY:
            return cached

        async with self._init_locks[name]:
            service = self._services.get(name)
            if service is None:
                service = await create_service(name, settings=settings)
                self._services[name] = service
            if service.status != ServiceStatus.READY:
                await service.initialize()
        return service

    def get_cached_service(self, name: str) -> BaseService:
        """Return an already-initialized service without triggering initialization.

        Args:
            name: Canonical service name.

        Returns:
            The cached, initialized service for ``name``.

        Raises:
            ServiceUnavailable: If :meth:`get_service` has not been
                awaited for ``name`` yet.
        """
        return self._require_cached(name)

    async def initialize_all(self, *, settings: Optional[Settings] = None) -> dict[str, HealthStatus]:
        """Construct and initialize every registered service.

        Intended for application startup, so every service's
        dependency wiring is validated up front rather than on first
        request.

        Args:
            settings: Optional settings override forwarded to every
                service's construction.

        Returns:
            Mapping of every canonical service name to the
            :class:`~app.services.types.HealthStatus` it reported
            immediately after initializing.
        """
        results: dict[str, HealthStatus] = {}
        for name in SERVICE_NAMES:
            service = await self.get_service(name, settings=settings)
            results[name] = await service.health_check()
        return results

    async def verify_dependency_graph(self) -> dict[str, Optional[str]]:
        """Verify every registered service can be constructed and initialized.

        Unlike :meth:`initialize_all`, failures are captured rather
        than raised, so a single misconfigured service does not stop
        the rest of the graph from being checked.

        Returns:
            Mapping of every canonical service name to ``None`` (the
            service constructed and initialized successfully) or an
            error message describing why it did not.
        """
        results: dict[str, Optional[str]] = {}
        for name in SERVICE_NAMES:
            try:
                await self.get_service(name)
            except Exception as exc:  # noqa: BLE001 - normalize any construction/init failure
                results[name] = str(exc)
            else:
                results[name] = None
        return results

    async def health_check_all(self) -> dict[str, HealthStatus]:
        """Run a health check against every currently cached service.

        Services that have never been requested (and therefore never
        constructed) are reported as
        :attr:`~app.services.types.HealthState.UNKNOWN` rather than
        being implicitly initialized as a side effect of a health
        check.

        Returns:
            Mapping of every canonical service name to its current
            :class:`~app.services.types.HealthStatus`.
        """
        results: dict[str, HealthStatus] = {}
        for name in SERVICE_NAMES:
            service = self._services.get(name)
            if service is None or service.status != ServiceStatus.READY:
                results[name] = HealthStatus(
                    state=HealthState.UNKNOWN,
                    service_name=name,
                    detail="Service has not been initialized yet.",
                )
                continue
            results[name] = await service.health_check()
        return results

    async def shutdown(self) -> None:
        """Shut down and clear every cached service instance.

        Safe to call even if no service was ever initialized.
        """
        for name, lock in self._init_locks.items():
            async with lock:
                service = self._services.get(name)
                if service is not None and service.status == ServiceStatus.READY:
                    await service.shutdown()
        self._services.clear()

    @classmethod
    def _reset_for_testing(cls) -> None:
        """Clear the singleton instance.

        Intended for use by test suites to obtain a clean
        ``ServiceManager`` between test cases. Not used by application
        code.
        """
        cls._instance = None


async def get_service_manager() -> ServiceManager:
    """Return the process-wide :class:`ServiceManager` singleton.

    This is the entry point the Routes layer should import instead of
    touching :class:`ServiceManager` directly.

    Returns:
        The shared :class:`ServiceManager` instance.
    """
    return await ServiceManager.get_instance()
