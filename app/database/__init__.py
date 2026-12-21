"""Database infrastructure layer.

This package provides the engine, connection pooling, session
management, transaction handling, and health monitoring the rest of
the application needs to talk to PostgreSQL — without any repository,
model, or business logic living here. Business entities (``Video``,
``Quiz``, ``Flashcard``, ``User``, etc.) and the queries that operate
on them are Service Layer concerns, built on top of this layer in a
later phase. Mirrors the public surface of ``app.providers`` and
``app.storage``.

Typical usage:
    >>> from app.database import get_database_manager
    >>> manager = await get_database_manager()
    >>> async with manager.session() as session:
    ...     await session.execute(...)  # Service Layer concern, not this layer

Connection configuration is entirely driven by application
configuration (``app.config.get_settings().database``) and resolved
through :mod:`app.database.config` and :mod:`app.database.factory` —
no other module should import ``app.config`` directly for database
settings.
"""

from app.database.base import Base, NAMING_CONVENTION, metadata
from app.database.config import DatabaseConfig
from app.database.connection import DatabaseConnection
from app.database.exceptions import (
    ConfigurationError,
    ConnectionError,
    DatabaseError,
    InitializationError,
    IntegrityError,
    MigrationError,
    QueryError,
    TransactionError,
)
from app.database.factory import create_database_connection
from app.database.health import check_health
from app.database.manager import DatabaseManager, get_database_manager
from app.database.registry import get_driver_dialect, list_supported_backends
from app.database.session import SessionFactory, get_session
from app.database.transaction import TransactionManager
from app.database.types import (
    ConnectionInfo,
    DatabaseBackend,
    DatabaseHealth,
    DatabaseHealthStatus,
    PoolInfo,
    TransactionResult,
    TransactionState,
)

__all__ = [
    "Base",
    "metadata",
    "NAMING_CONVENTION",
    "DatabaseConfig",
    "DatabaseConnection",
    "SessionFactory",
    "get_session",
    "TransactionManager",
    "check_health",
    "DatabaseManager",
    "get_database_manager",
    "create_database_connection",
    "get_driver_dialect",
    "list_supported_backends",
    "DatabaseBackend",
    "DatabaseHealthStatus",
    "DatabaseHealth",
    "ConnectionInfo",
    "PoolInfo",
    "TransactionState",
    "TransactionResult",
    "DatabaseError",
    "ConfigurationError",
    "InitializationError",
    "ConnectionError",
    "TransactionError",
    "MigrationError",
    "IntegrityError",
    "QueryError",
]
