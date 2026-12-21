"""Enterprise base class for the Business Service Layer.

``BaseService`` implements every piece of scaffolding a concrete
service (``VideoService``, ``QuizService``, etc.) would otherwise have
to reimplement: structured start/complete/fail operation logging with
duration tracking, lifecycle hooks (``initialize``/``shutdown``),
dependency-presence validation, health-check plumbing, and read-only
access to application settings and service metadata. It contains no
Gateway, Repository, Storage, or Pipeline calls of its own — those are
exactly what concrete subclasses are constructed with and orchestrate.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Optional, TypeVar

from app.config import Settings, get_settings
from app.services.exceptions import DependencyError
from app.services.types import HealthState, HealthStatus, ServiceMetadata, ServiceStatus

__all__ = ["BaseService"]

T = TypeVar("T")

# Version stamped onto a service's metadata when a concrete subclass
# does not specify one. Concrete services should override this by
# passing ``version=`` to ``super().__init__`` once they start
# versioning independently of the package as a whole.
DEFAULT_SERVICE_VERSION = "1.0.0"


class BaseService:
    """Common scaffolding every Business Service Layer service inherits.

    Attributes:
        settings: The application settings instance this service was
            constructed with.
    """

    def __init__(
        self,
        *,
        name: str,
        description: str,
        dependencies: tuple[str, ...] = (),
        version: str = DEFAULT_SERVICE_VERSION,
        settings: Optional[Settings] = None,
    ) -> None:
        """Store identity, metadata, and shared collaborators for this service.

        Concrete subclasses call this first, then use
        :meth:`_require_dependency` to validate each constructor
        argument specific to them (a gateway manager, a session
        factory, a storage backend, a pipeline manager).

        Args:
            name: Short, unique service identifier (e.g. ``"video"``),
                used in logging and metadata.
            description: One-line summary of this service's
                responsibility.
            dependencies: Names of the collaborators this instance was
                constructed with, for diagnostics and dependency-graph
                verification.
            version: Semantic version of this service's implementation.
            settings: Application settings. Defaults to
                :func:`app.config.get_settings` when omitted.
        """
        self._name = name
        self._description = description
        self._dependency_names = dependencies
        self._version = version
        self.settings = settings or get_settings()
        self._status = ServiceStatus.UNINITIALIZED
        self._initialized_at: Optional[datetime] = None
        self._logger = logging.getLogger(f"app.services.{name}")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _require_dependency(self, value: Optional[T], dependency_name: str) -> T:
        """Assert a constructor-injected dependency was actually supplied.

        Args:
            value: The dependency value to check.
            dependency_name: Human-readable name of the dependency, for
                the error message.

        Returns:
            ``value``, unchanged, once confirmed non-``None``.

        Raises:
            DependencyError: If ``value`` is ``None``.
        """
        if value is None:
            raise DependencyError(
                f"Missing required dependency '{dependency_name}'.",
                service_name=self._name,
            )
        return value

    def _start_operation(self, operation: str) -> float:
        """Log the start of an operation and return its start mark.

        Args:
            operation: Name of the operation beginning (e.g.
                ``"upload"``).

        Returns:
            A ``time.perf_counter()`` value to later pass to
            :meth:`_complete_operation` or :meth:`_fail_operation`.
        """
        self._logger.info("%s.%s started", self._name, operation)
        return time.perf_counter()

    def _complete_operation(self, operation: str, started_at: float) -> float:
        """Log the successful completion of an operation, with duration.

        Args:
            operation: Name of the operation that completed.
            started_at: The value returned by :meth:`_start_operation`.

        Returns:
            The operation's duration, in milliseconds.
        """
        duration_ms = (time.perf_counter() - started_at) * 1000
        self._logger.info(
            "%s.%s completed in %.2fms", self._name, operation, duration_ms
        )
        return duration_ms

    def _fail_operation(self, operation: str, started_at: float, exc: BaseException) -> float:
        """Log the failure of an operation, with duration.

        Args:
            operation: Name of the operation that failed.
            started_at: The value returned by :meth:`_start_operation`.
            exc: The exception that caused the failure.

        Returns:
            The operation's duration, in milliseconds.
        """
        duration_ms = (time.perf_counter() - started_at) * 1000
        self._logger.error(
            "%s.%s failed after %.2fms: %s", self._name, operation, duration_ms, exc
        )
        return duration_ms

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        """This service's short, unique identifier.

        Returns:
            The service name passed to the constructor.
        """
        return self._name

    @property
    def status(self) -> ServiceStatus:
        """This service's current lifecycle status.

        Returns:
            The current :class:`~app.services.types.ServiceStatus`.
        """
        return self._status

    @property
    def metadata(self) -> ServiceMetadata:
        """Descriptive metadata about this service instance.

        Returns:
            A snapshot :class:`~app.services.types.ServiceMetadata`.
        """
        return ServiceMetadata(
            name=self._name,
            version=self._version,
            description=self._description,
            dependencies=self._dependency_names,
            status=self._status,
            initialized_at=self._initialized_at,
        )

    async def initialize(self) -> None:
        """Transition this service into the ready state.

        The default implementation performs no I/O — every
        dependency this service needs was already validated (via
        :meth:`_require_dependency`) and, where applicable,
        already initialized by its own manager (e.g. a gateway is
        lazily initialized by
        :class:`~app.gateways.manager.GatewayManager` on first use, a
        session factory requires no separate initialization). Concrete
        services that need to eagerly verify connectivity should
        override this and call ``await super().initialize()`` last.

        Raises:
            InitializationError: If a subclass override fails to
                prepare this service for use.
        """
        self._status = ServiceStatus.INITIALIZING
        self._status = ServiceStatus.READY
        self._initialized_at = datetime.now(timezone.utc)
        self._logger.info("%s initialized", self._name)

    async def shutdown(self) -> None:
        """Release this service and mark it unavailable.

        The default implementation performs no I/O, since this
        service does not own any dependency's lifecycle (each
        dependency's owning manager is responsible for its own
        shutdown). Concrete services that hold service-specific
        resources should override this and call ``await
        super().shutdown()`` last.
        """
        self._status = ServiceStatus.SHUTTING_DOWN
        self._status = ServiceStatus.SHUTDOWN
        self._logger.info("%s shut down", self._name)

    async def health_check(self) -> HealthStatus:
        """Report this service's current health.

        The default implementation derives health entirely from
        :attr:`status`. Concrete services with external dependencies
        worth probing (e.g. a gateway's own health check) should
        override this and combine their result with ``await
        super().health_check()``.

        Returns:
            This service's current :class:`~app.services.types.HealthStatus`.
        """
        state_by_status = {
            ServiceStatus.READY: HealthState.HEALTHY,
            ServiceStatus.DEGRADED: HealthState.DEGRADED,
            ServiceStatus.INITIALIZING: HealthState.UNKNOWN,
            ServiceStatus.UNINITIALIZED: HealthState.UNKNOWN,
            ServiceStatus.SHUTTING_DOWN: HealthState.UNHEALTHY,
            ServiceStatus.SHUTDOWN: HealthState.UNHEALTHY,
            ServiceStatus.ERROR: HealthState.UNHEALTHY,
        }
        return HealthStatus(
            state=state_by_status.get(self._status, HealthState.UNKNOWN),
            service_name=self._name,
            detail=None if self._status == ServiceStatus.READY else f"status={self._status.value}",
        )


# ----------------------------------------------------------------------
# End-of-file notes
# ----------------------------------------------------------------------
# BaseService deliberately has no abstract methods: each concrete
# service's public API (upload/delete/retry for VideoService,
# generate/submit/evaluate for QuizService, etc.) is shaped entirely
# by that service's own responsibility and does not fit one shared
# contract. What every service shares is lifecycle, logging, and
# metadata — exactly what lives here.
