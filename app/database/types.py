"""Shared type definitions for the database infrastructure layer.

This module defines the vocabulary shared between
:mod:`app.database.config`, :mod:`app.database.connection`,
:mod:`app.database.session`, :mod:`app.database.transaction`,
:mod:`app.database.health`, :mod:`app.database.registry`, and
:mod:`app.database.manager`. It contains data shapes only — no engine
creation, no SQL execution, and no business logic. Mirrors
``app.providers.types`` and ``app.storage.types`` in structure.

``DatabaseBackend`` is defined locally rather than reused from
``app.config.constants`` because no such enum exists there yet — unlike
``StorageBackend``, which this codebase already established as shared
vocabulary in the Configuration Layer. Following the same "reuse, don't
duplicate" principle, if a database backend enum is later added to
``app.config.constants``, this module's ``DatabaseBackend`` should be
re-pointed there rather than kept as a second definition.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


__all__ = [
    "DatabaseBackend",
    "DatabaseHealthStatus",
    "DatabaseHealth",
    "ConnectionInfo",
    "PoolInfo",
    "TransactionState",
    "TransactionResult",
]


class DatabaseBackend(str, Enum):
    """Database backends the infrastructure layer can target.

    Attributes:
        POSTGRESQL: Production backend, per the architecture
            specification.
        SQLITE: Lightweight backend used for local development and
            testing this layer without a running Postgres instance.
    """

    POSTGRESQL = "postgresql"
    SQLITE = "sqlite"


class DatabaseHealthStatus(str, Enum):
    """Coarse-grained health state of a database connection."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ConnectionInfo:
    """Static, non-sensitive information describing a database connection.

    Attributes:
        backend: Which database backend this connection targets.
        host: Database server hostname (``None`` for file-based
            backends such as SQLite).
        port: Database server port (``None`` for file-based backends).
        database_name: Database/schema name.
        driver: SQLAlchemy dialect+driver string in use (e.g.
            ``"postgresql+asyncpg"``).
    """

    backend: DatabaseBackend
    database_name: str
    driver: str
    host: Optional[str] = None
    port: Optional[int] = None


@dataclass(frozen=True, slots=True)
class PoolInfo:
    """A point-in-time snapshot of connection pool utilization.

    Attributes:
        pool_size: Configured number of persistent connections.
        checked_in: Connections currently idle in the pool.
        checked_out: Connections currently checked out (in use).
        overflow: Connections currently open beyond ``pool_size``.
        max_overflow: Configured ceiling on ``overflow``.
    """

    pool_size: int
    checked_in: int
    checked_out: int
    overflow: int
    max_overflow: int


@dataclass(frozen=True, slots=True)
class DatabaseHealth:
    """Result of a database health check.

    Attributes:
        status: The coarse-grained health state.
        connection_info: Which backend/database was checked.
        latency_ms: Round-trip time of the health check itself, in
            milliseconds, when the check completed (successfully or
            not) quickly enough to measure.
        pool_info: Pool utilization at the time of the check, when
            available.
        detail: Optional human-readable detail (e.g. an error
            summary).
        checked_at: When this health check was performed.
    """

    status: DatabaseHealthStatus
    connection_info: ConnectionInfo
    latency_ms: Optional[float] = None
    pool_info: Optional[PoolInfo] = None
    detail: Optional[str] = None
    checked_at: datetime = field(default_factory=_utc_now)


class TransactionState(str, Enum):
    """Lifecycle state of a single transaction."""

    ACTIVE = "active"
    COMMITTED = "committed"
    ROLLED_BACK = "rolled_back"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class TransactionResult:
    """Outcome of a completed (committed, rolled back, or failed) transaction.

    Attributes:
        transaction_id: Identifier correlating this result with the
            transaction that produced it.
        state: The final state the transaction ended in.
        started_at: When the transaction began.
        completed_at: When the transaction reached ``state``.
        savepoint_name: Name of the savepoint this result corresponds
            to, when the transaction was a nested transaction rather
            than the outermost one.
        error_message: Human-readable failure summary, present only
            when ``state`` is ``FAILED`` or ``ROLLED_BACK`` due to an
            error.
    """

    transaction_id: str
    state: TransactionState
    started_at: datetime
    completed_at: datetime
    savepoint_name: Optional[str] = None
    error_message: Optional[str] = None
