"""Custom exceptions for the Business Service Layer.

Every error raised anywhere inside ``app.services`` is an instance of
:class:`ServiceError` (or one of its subclasses) so that the Routes
layer (a later phase) can catch orchestration failures with a single,
predictable exception family instead of depending on
``app.gateways``, ``app.repositories``, ``app.storage``, or
``app.pipelines`` exception types directly. Mirrors
``app.gateways.exceptions`` and ``app.repositories.exceptions`` in
structure: one base class, shared message formatting, narrow
subclasses for the failure modes calling code actually needs to
distinguish.
"""

from __future__ import annotations

from typing import Optional

__all__ = [
    "ServiceError",
    "InitializationError",
    "ValidationError",
    "DependencyError",
    "ExecutionError",
    "ConfigurationError",
    "OperationCancelled",
    "ResourceNotFound",
    "DuplicateResource",
    "ServiceUnavailable",
]


class ServiceError(Exception):
    """Base class for every exception raised by the Business Service Layer.

    Attributes:
        message: Human-readable description of the failure.
        service_name: Optional name of the service involved, if known.
    """

    def __init__(self, message: str, *, service_name: Optional[str] = None) -> None:
        """Initialize the exception and format its display message.

        Args:
            message: Human-readable description of the failure.
            service_name: Optional name of the service involved.
        """
        self.message = message
        self.service_name = service_name
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Build the final exception message, prefixed with service context.

        Returns:
            ``"[service_name] message"`` when :attr:`service_name` is
            set, otherwise just :attr:`message`.
        """
        if self.service_name:
            return f"[{self.service_name}] {self.message}"
        return self.message


class InitializationError(ServiceError):
    """Raised when a service fails to initialize.

    Covers a service's :meth:`~app.services.base.BaseService.initialize`
    hook failing — typically because a required dependency (a gateway,
    repository session factory, or storage backend) could not be
    reached or validated.
    """


class ValidationError(ServiceError):
    """Raised when a service rejects its input before orchestrating work.

    This is orchestration-level input validation (a required argument
    is missing, a referenced id is malformed, a value is out of
    range) performed before any Gateway, Repository, Storage, or
    Pipeline call is made — not the structural validation each of
    those layers already performs on its own inputs.
    """


class DependencyError(ServiceError):
    """Raised when a service's constructor-injected dependency is missing or invalid.

    Raised by :meth:`~app.services.base.BaseService._require_dependency`
    when a required collaborator (gateway manager, session factory,
    storage backend, pipeline manager) was not supplied at
    construction time.
    """


class ExecutionError(ServiceError):
    """Raised when an orchestrated operation fails at runtime.

    Wraps a lower-layer failure (a ``GatewayError``,
    ``RepositoryError``, ``StorageError``, or ``PipelineError``)
    without re-interpreting its meaning, so that calling code above
    the Service Layer never needs to import any of those layers'
    exception modules to handle a failure.
    """


class ConfigurationError(ServiceError):
    """Raised when a service is misconfigured (bad or missing settings)."""


class OperationCancelled(ServiceError):
    """Raised when an in-flight operation was cancelled before completion."""


class ResourceNotFound(ServiceError):
    """Raised when an operation references a resource that does not exist.

    Attributes:
        resource_id: The identifier that could not be found, if
            known.
    """

    def __init__(
        self,
        message: str,
        *,
        service_name: Optional[str] = None,
        resource_id: Optional[object] = None,
    ) -> None:
        """Initialize the exception with the missing resource's identifier.

        Args:
            message: Human-readable description of the failure.
            service_name: Optional name of the service involved.
            resource_id: Optional identifier of the missing resource.
        """
        self.resource_id = resource_id
        super().__init__(message, service_name=service_name)


class DuplicateResource(ServiceError):
    """Raised when an operation would create a resource that already exists."""


class ServiceUnavailable(ServiceError):
    """Raised when a service cannot currently serve requests.

    Distinct from :class:`DependencyError` (a construction-time
    problem): this is raised at call time, e.g. when
    :attr:`~app.services.base.BaseService.status` is not
    :attr:`~app.services.types.ServiceStatus.READY`.
    """
