"""Async database engine creation and connection lifecycle.

``DatabaseConnection`` owns exactly one thing: the SQLAlchemy
``AsyncEngine`` and the pool it manages. It does not know about
sessions (see :mod:`app.database.session`), transactions (see
:mod:`app.database.transaction`), or health semantics beyond exposing
raw pool statistics (see :mod:`app.database.health`, which builds on
top of this module).

Mirrors the constructor discipline established in
``app.providers.base`` and ``app.storage.base``: the constructor only
stores configuration, and all engine construction happens in
:meth:`DatabaseConnection.connect`.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import Pool

from app.database.config import DatabaseConfig
from app.database.exceptions import ConnectionError as DatabaseConnectionError
from app.database.exceptions import InitializationError
from app.database.types import ConnectionInfo, DatabaseBackend, PoolInfo
from app.database.registry import get_driver_dialect


class DatabaseConnection:
    """Owns the async engine and connection pool for one configuration.

    Attributes:
        config: The configuration this connection was constructed
            with.
    """

    def __init__(self, config: DatabaseConfig) -> None:
        """Store configuration only; no engine is created here.

        Args:
            config: Configuration describing what to connect to and
                how the pool should be sized.
        """
        self.config = config
        self._engine: Optional[AsyncEngine] = None

    @property
    def is_connected(self) -> bool:
        """Whether :meth:`connect` has been called successfully.

        Returns:
            ``True`` once an engine has been created and not yet
            disposed.
        """
        return self._engine is not None

    @property
    def engine(self) -> AsyncEngine:
        """The active async engine.

        Returns:
            The SQLAlchemy ``AsyncEngine`` created by :meth:`connect`.

        Raises:
            DatabaseConnectionError: If :meth:`connect` has not been
                called yet.
        """
        if self._engine is None:
            raise DatabaseConnectionError(
                "No engine available. Call 'await connection.connect()' "
                "first.",
                backend_name=self.config.backend.value,
            )
        return self._engine

    async def connect(self) -> AsyncEngine:
        """Create and return the async engine, constructing it if needed.

        Idempotent: calling this again while already connected returns
        the existing engine rather than creating a second one.

        Returns:
            The active ``AsyncEngine``.

        Raises:
            InitializationError: If engine construction fails (e.g. an
                unsupported driver, or a malformed connection URL).
        """
        if self._engine is not None:
            return self._engine

        engine_kwargs: dict[str, object] = {
            "echo": self.config.echo_sql,
            "pool_pre_ping": True,
        }
        # SQLite's default async pool (StaticPool/NullPool) does not
        # accept QueuePool-specific sizing arguments. Those only apply
        # to backends that actually use a QueuePool, i.e. PostgreSQL.
        if self.config.backend is not DatabaseBackend.SQLITE:
            engine_kwargs.update(
                pool_size=self.config.pool_size,
                max_overflow=self.config.max_overflow,
                pool_timeout=self.config.pool_timeout_seconds,
            )

        try:
            self._engine = create_async_engine(self.config.build_url(), **engine_kwargs)
        except Exception as exc:
            raise InitializationError(
                f"Failed to create database engine: {exc}",
                backend_name=self.config.backend.value,
            ) from exc

        return self._engine

    async def disconnect(self) -> None:
        """Dispose of the engine and its connection pool.

        Safe to call even if :meth:`connect` was never called.
        """
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None

    def get_connection_info(self) -> ConnectionInfo:
        """Describe this connection's target, without exposing credentials.

        Returns:
            Static, non-sensitive connection metadata.
        """
        return ConnectionInfo(
            backend=self.config.backend,
            database_name=self.config.database_name,
            driver=get_driver_dialect(self.config.backend),
            host=self.config.host,
            port=self.config.port,
        )

    def get_pool_info(self) -> PoolInfo:
        """Snapshot current connection pool utilization.

        Returns:
            Pool statistics read from the underlying SQLAlchemy pool.

        Raises:
            DatabaseConnectionError: If :meth:`connect` has not been
                called yet.
        """
        pool: Pool = self.engine.pool
        checked_out = pool.checkedout() if hasattr(pool, "checkedout") else 0
        checked_in = pool.checkedin() if hasattr(pool, "checkedin") else 0
        overflow = pool.overflow() if hasattr(pool, "overflow") else 0
        # SQLite's default pool (NullPool/StaticPool in async mode)
        # doesn't track a fixed size the way QueuePool does.
        configured_size = getattr(pool, "size", None)
        pool_size = configured_size() if callable(configured_size) else self.config.pool_size

        return PoolInfo(
            pool_size=pool_size,
            checked_in=checked_in,
            checked_out=checked_out,
            overflow=max(overflow, 0),
            max_overflow=self.config.max_overflow,
        )
