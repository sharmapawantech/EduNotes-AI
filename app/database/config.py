"""Database configuration abstraction.

``DatabaseConfig`` is the database layer's own, immutable view of
configuration — decoupled from ``app.config.Settings`` so that the
rest of ``app.database`` never imports the global settings object
directly. This module is the *only* seam between the Configuration
Layer and the Database Layer, mirroring how ``app.storage.factory``
and ``app.providers.factory`` are the only files in their respective
layers that import ``app.config``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from pydantic import SecretStr

from app.config import Settings, get_settings
from app.database.registry import get_driver_dialect
from app.database.types import DatabaseBackend

__all__ = ["DatabaseConfig"]


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    """Immutable, database-layer-native configuration.

    Attributes:
        backend: Which database backend to connect to.
        host: Database server hostname (unused for SQLite).
        port: Database server port (unused for SQLite).
        database_name: Database/schema name, or a file path for
            SQLite.
        user: Connection username (unused for SQLite).
        password: Connection password (unused for SQLite).
        pool_size: Number of persistent connections kept in the pool.
        max_overflow: Number of temporary connections allowed above
            ``pool_size`` under load.
        pool_timeout_seconds: Seconds to wait for a connection before
            raising a timeout error.
        echo_sql: Whether the engine should log every emitted SQL
            statement.
    """

    backend: DatabaseBackend
    database_name: str
    host: Optional[str] = None
    port: Optional[int] = None
    user: Optional[str] = None
    password: Optional[SecretStr] = None
    pool_size: int = 10
    max_overflow: int = 20
    pool_timeout_seconds: int = 30
    echo_sql: bool = False

    @classmethod
    def from_settings(cls, settings: Optional[Settings] = None) -> "DatabaseConfig":
        """Build a :class:`DatabaseConfig` from application settings.

        Args:
            settings: Optional settings instance to read configuration
                from. Defaults to the process-wide cached settings via
                :func:`app.config.get_settings`.

        Returns:
            A :class:`DatabaseConfig` populated from
            ``settings.database``, targeting the PostgreSQL backend
            (the only backend ``app.config.DatabaseSettings`` models,
            per the architecture specification).
        """
        resolved_settings = settings or get_settings()
        db_settings = resolved_settings.database
        return cls(
            backend=DatabaseBackend.POSTGRESQL,
            database_name=db_settings.name,
            host=db_settings.host,
            port=db_settings.port,
            user=db_settings.user,
            password=db_settings.password,
            pool_size=db_settings.pool_size,
            max_overflow=db_settings.max_overflow,
            pool_timeout_seconds=db_settings.pool_timeout_seconds,
            echo_sql=db_settings.echo_sql,
        )

    def build_url(self) -> str:
        """Assemble an async SQLAlchemy connection URL for this configuration.

        Returns:
            A connection URL whose scheme is the async driver
            registered for :attr:`backend` (see
            :mod:`app.database.registry`). The password, if present,
            is resolved from ``SecretStr`` only at this point of use.
        """
        driver = get_driver_dialect(self.backend)

        if self.backend is DatabaseBackend.SQLITE:
            return f"{driver}:///{self.database_name}"

        from urllib.parse import quote_plus

        user = quote_plus(self.user or "")
        password = quote_plus(self.password.get_secret_value()) if self.password else ""
        return f"{driver}://{user}:{password}@{self.host}:{self.port}/{self.database_name}"
