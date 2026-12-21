"""Async session factory and dependency helpers.

``SessionFactory`` wraps SQLAlchemy's ``async_sessionmaker``, bound to
a :class:`~app.database.connection.DatabaseConnection`'s engine. It
exposes both a context-manager style (``async with factory.session()
as session``) and a plain async-generator dependency helper
(``get_session``) shaped for FastAPI's ``Depends(...)`` — even though
this phase does not itself define any FastAPI routes.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.connection import DatabaseConnection
from app.database.exceptions import InitializationError


class SessionFactory:
    """Builds and hands out ``AsyncSession`` instances for one connection.

    Attributes:
        connection: The connection this factory creates sessions
            against.
    """

    def __init__(self, connection: DatabaseConnection) -> None:
        """Store the connection this factory will build sessions from.

        The underlying ``async_sessionmaker`` is not constructed until
        :meth:`configure` is called, since it requires an active
        engine.

        Args:
            connection: The connection to bind sessions to.
        """
        self.connection = connection
        self._sessionmaker: async_sessionmaker[AsyncSession] | None = None

    def configure(self) -> async_sessionmaker[AsyncSession]:
        """Build (or return the cached) session maker bound to the engine.

        Returns:
            A configured ``async_sessionmaker``.

        Raises:
            InitializationError: If the underlying connection has not
                been connected yet.
        """
        if self._sessionmaker is not None:
            return self._sessionmaker

        if not self.connection.is_connected:
            raise InitializationError(
                "Cannot configure a session factory before the "
                "connection is established. Call "
                "'await connection.connect()' first.",
                backend_name=self.connection.config.backend.value,
            )

        self._sessionmaker = async_sessionmaker(
            bind=self.connection.engine,
            expire_on_commit=False,
            autoflush=False,
        )
        return self._sessionmaker

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Provide a single ``AsyncSession`` for the duration of a ``with`` block.

        The session is always closed on exit; it is the caller's
        responsibility to commit or roll back (see
        :mod:`app.database.transaction` for a transaction-scoped
        wrapper that handles this automatically).

        Yields:
            A fresh ``AsyncSession``.
        """
        sessionmaker = self.configure()
        session = sessionmaker()
        try:
            yield session
        finally:
            await session.close()


async def get_session(factory: SessionFactory) -> AsyncIterator[AsyncSession]:
    """FastAPI-``Depends``-shaped dependency yielding a database session.

    This is a plain function (not bound to any specific
    ``SessionFactory`` instance) so that wiring it up as a FastAPI
    dependency in a later phase is a matter of partial-applying or
    wrapping it with the process's actual factory (obtained from
    :mod:`app.database.manager`) — this layer does not import FastAPI
    itself.

    Args:
        factory: The session factory to draw a session from.

    Yields:
        A fresh ``AsyncSession``, closed automatically when the
        dependency scope ends.
    """
    async with factory.session() as session:
        yield session
