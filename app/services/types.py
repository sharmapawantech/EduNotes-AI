"""Shared type definitions for the Business Service Layer.

This module defines the vocabulary shared between
:mod:`app.services.base`, the manager, the registry, the factory, and
every concrete service. It contains data shapes only — no Gateway,
Repository, Storage, or Pipeline calls, and no business logic.

All result dataclasses are immutable (``frozen=True``) so a result
handed back to a caller cannot be mutated out from under the service
that produced it. ``PipelineState`` is re-exported (not redefined)
from :mod:`app.pipelines.states` — the Service Layer tracks pipeline
progress using the Pipeline Layer's own vocabulary rather than
inventing a second, competing one.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Generic, Optional, TypeVar

if TYPE_CHECKING:
    from app.pipelines.states import PipelineState

__all__ = [
    "ServiceStatus",
    "ExecutionState",
    "HealthState",
    "HealthStatus",
    "ServiceMetadata",
    "ServiceResult",
    "OperationResult",
    # "PipelineState",  # re-exported from app.pipelines.states to avoid circular import
]

T = TypeVar("T")


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class ServiceStatus(str, Enum):
    """Lifecycle status of a :class:`~app.services.base.BaseService` instance."""

    UNINITIALIZED = "uninitialized"
    INITIALIZING = "initializing"
    READY = "ready"
    DEGRADED = "degraded"
    SHUTTING_DOWN = "shutting_down"
    SHUTDOWN = "shutdown"
    ERROR = "error"


class ExecutionState(str, Enum):
    """Outcome state of a single orchestrated service operation."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class HealthState(str, Enum):
    """Coarse-grained health state reported by a health check."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class HealthStatus:
    """Result of a service health check.

    Attributes:
        state: The coarse-grained health state.
        service_name: Name of the service that was checked.
        detail: Optional human-readable detail (e.g. an error
            summary, or which dependency is unreachable).
        checked_at: When the health check was performed.
    """

    state: HealthState
    service_name: str
    detail: Optional[str] = None
    checked_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True, slots=True)
class ServiceMetadata:
    """Descriptive, mostly-static information about a service instance.

    Attributes:
        name: Short, unique service identifier (e.g. ``"video"``).
        version: Semantic version of this service's implementation.
        description: One-line summary of the service's responsibility.
        dependencies: Names of the collaborators this service was
            constructed with (for dependency-graph verification and
            diagnostics), e.g. ``("session_factory", "storage")``.
        status: The service's current lifecycle status.
        initialized_at: When :meth:`~app.services.base.BaseService.initialize`
            last completed successfully, if ever.
    """

    name: str
    version: str
    description: str
    dependencies: tuple[str, ...]
    status: ServiceStatus
    initialized_at: Optional[datetime] = None


@dataclass(frozen=True, slots=True)
class ServiceResult(Generic[T]):
    """Normalized outcome of a service operation that returns data.

    Attributes:
        success: Whether the operation completed without error.
        data: The operation's return value, present only when
            ``success`` is ``True``.
        error: Human-readable failure summary, present only when
            ``success`` is ``False``.
        execution_state: The operation's terminal execution state.
        started_at: When the operation began.
        completed_at: When the operation reached a terminal state.
        duration_ms: Wall-clock duration of the operation, in
            milliseconds.
    """

    success: bool
    data: Optional[T]
    error: Optional[str]
    execution_state: ExecutionState
    started_at: datetime
    completed_at: datetime
    duration_ms: float

    @classmethod
    def ok(cls, data: T, *, started_at: float) -> "ServiceResult[T]":
        """Build a successful result from a ``time.perf_counter()`` start mark.

        Args:
            data: The operation's return value.
            started_at: The ``time.perf_counter()`` value captured
                when the operation began.

        Returns:
            A ``ServiceResult`` with ``success=True`` and
            ``execution_state=ExecutionState.SUCCEEDED``.
        """
        return cls(
            success=True,
            data=data,
            error=None,
            execution_state=ExecutionState.SUCCEEDED,
            started_at=_utc_now(),
            completed_at=_utc_now(),
            duration_ms=(time.perf_counter() - started_at) * 1000,
        )

    @classmethod
    def fail(
        cls,
        error: str,
        *,
        started_at: float,
        execution_state: ExecutionState = ExecutionState.FAILED,
    ) -> "ServiceResult[T]":
        """Build a failed result from a ``time.perf_counter()`` start mark.

        Args:
            error: Human-readable failure summary.
            started_at: The ``time.perf_counter()`` value captured
                when the operation began.
            execution_state: The terminal state to record. Defaults
                to :attr:`ExecutionState.FAILED`; pass
                :attr:`ExecutionState.CANCELLED` for a cancellation.

        Returns:
            A ``ServiceResult`` with ``success=False``.
        """
        return cls(
            success=False,
            data=None,
            error=error,
            execution_state=execution_state,
            started_at=_utc_now(),
            completed_at=_utc_now(),
            duration_ms=(time.perf_counter() - started_at) * 1000,
        )


@dataclass(frozen=True, slots=True)
class OperationResult:
    """Normalized outcome of a service operation with no data payload.

    Used for operations whose meaningful result is "did it succeed"
    rather than a returned value (e.g. ``delete``, ``cancel``).

    Attributes:
        operation: Name of the operation performed (e.g. ``"delete"``).
        success: Whether the operation completed without error.
        message: Human-readable outcome summary.
        execution_state: The operation's terminal execution state.
        duration_ms: Wall-clock duration of the operation, in
            milliseconds.
    """

    operation: str
    success: bool
    message: str
    execution_state: ExecutionState
    duration_ms: float
