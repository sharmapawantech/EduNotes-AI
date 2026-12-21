"""Singleton database manager.

``DatabaseManager`` is the single runtime object the rest of the
application asks for "the database." It is responsible for
lazy-loading, connecting once, and caching the
:class:`~app.database.connection.DatabaseConnection` and
:class:`~app.database.session.SessionFactory` built by
:mod:`app.database.factory`. Mirrors
``app.providers.provider_manager.ProviderManager`` and
``app.storage.manager.StorageManager`` exactly in lifecycle style.

This is the one intentional piece of global state in the database
layer, exposed only through :func:`get_database_manager`.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import ClassVar, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import DatabaseConnection
from app.database.exceptions import InitializationError
from app.database.factory import create_database_connection
from app.database.health import check_health
from app.database.session import SessionFactory
from app.database.types import DatabaseHealth


class DatabaseManager:
    """Lazily connects, initializes, and caches the active database connection.

    Only one instance of this class exists per process, obtained via
    :meth:`get_instance` (or the module-level :func:`get_database_manager`
    helper). Direct instantiation is not supported.
    """

    _instance: ClassVar[Optional["DatabaseManager"]] = None
    _instance_lock: ClassVar[asyncio.Lock] = asyncio.Lock()

    def __init__(self) -> None:
        """Initialize empty internal state.

        Raises:
            RuntimeError: If called directly instead of through
                :meth:`get_instance`.
        """
        if DatabaseManager._instance is not None:
            raise RuntimeError(
                "DatabaseManager is a singleton; use "
                "DatabaseManager.get_instance() instead of instantiating "
                "it directly."
            )
        self._connection: Optional[DatabaseConnection] = None
        self._session_factory: Optional[SessionFactory] = None
        self._init_lock = asyncio.Lock()

    @classmethod
    async def get_instance(cls) -> "DatabaseManager":
        """Return the process-wide singleton instance, creating it if needed.

        Returns:
            The shared :class:`DatabaseManager` instance.
        """
        if cls._instance is not None:
            return cls._instance

        async with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
        return cls._instance

    async def get_connection(self) -> DatabaseConnection:
        """Return the active database connection, connecting it if needed.

        The connection is constructed via
        :func:`app.database.factory.create_database_connection` on
        first access and cached for the lifetime of the process.

        Returns:
            The connected, ready-to-use
            :class:`~app.database.connection.DatabaseConnection`.
        """
        if self._connection is not None and self._connection.is_connected:
            return self._connection

        async with self._init_lock:
            if self._connection is None:
                self._connection = create_database_connection()
            if not self._connection.is_connected:
                await self._connection.connect()
        return self._connection

    async def get_session_factory(self) -> SessionFactory:
        """Return the active session factory, configuring it if needed.

        Returns:
            A :class:`~app.database.session.SessionFactory` bound to
            the active connection.
        """
        connection = await self.get_connection()
        if self._session_factory is None:
            self._session_factory = SessionFactory(connection)
        self._session_factory.configure()
        return self._session_factory

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Convenience context manager yielding a session from the active factory.

        Yields:
            A fresh ``AsyncSession``.
        """
        factory = await self.get_session_factory()
        async with factory.session() as session:
            yield session

    async def health_check(self) -> DatabaseHealth:
        """Check whether the active database connection is currently usable.

        Returns:
            The current health status.

        Raises:
            InitializationError: If no connection has been established
                yet.
        """
        if self._connection is None:
            raise InitializationError(
                "Cannot health-check before the database has been "
                "initialized. Call 'await manager.get_connection()' "
                "first."
            )
        return await check_health(self._connection)

    async def shutdown(self) -> None:
        """Disconnect and clear the cached connection and session factory.

        Safe to call even if the database was never initialized.
        """
        async with self._init_lock:
            if self._connection is not None:
                await self._connection.disconnect()
            self._connection = None
            self._session_factory = None

    @classmethod
    def _reset_for_testing(cls) -> None:
        """Clear the singleton instance.

        Intended for use by test suites in later phases to obtain a
        clean ``DatabaseManager`` between test cases. Not used by
        application code.
        """
        cls._instance = None


async def get_database_manager() -> DatabaseManager:
    """Return the process-wide :class:`DatabaseManager` singleton.

    This is the entry point the rest of the application should import
    instead of touching :class:`DatabaseManager` directly.

    Returns:
        The shared :class:`DatabaseManager` instance.
    """
    return await DatabaseManager.get_instance()
