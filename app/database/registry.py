"""Registry of supported database backends.

This is the single place in the codebase where a
:class:`~app.database.types.DatabaseBackend` is associated with the
SQLAlchemy async dialect+driver string used to connect to it. Mirrors
``app.providers.registry`` and ``app.storage.registry`` in structure,
adapted for the fact that SQLAlchemy backends are identified by driver
strings rather than by a class to instantiate — there is one
:class:`~app.database.connection.DatabaseConnection` implementation,
parameterized by backend, rather than one class per backend.
"""

from __future__ import annotations

from app.database.exceptions import ConfigurationError
from app.database.types import DatabaseBackend

_DRIVER_REGISTRY: dict[DatabaseBackend, str] = {
    DatabaseBackend.POSTGRESQL: "postgresql+asyncpg",
    DatabaseBackend.SQLITE: "sqlite+aiosqlite",
}


def get_driver_dialect(backend: DatabaseBackend) -> str:
    """Resolve a database backend to its async SQLAlchemy dialect+driver string.

    Args:
        backend: The database backend to resolve.

    Returns:
        The dialect+driver string (e.g. ``"postgresql+asyncpg"``) to
        use as the URL scheme when building a connection string.

    Raises:
        ConfigurationError: If no driver is registered for ``backend``.
    """
    try:
        return _DRIVER_REGISTRY[backend]
    except KeyError as exc:
        raise ConfigurationError(
            f"No async driver registered for backend '{backend.value}'.",
            backend_name=backend.value,
        ) from exc


def list_supported_backends() -> tuple[DatabaseBackend, ...]:
    """List every database backend currently registered.

    Returns:
        A tuple of all registered :class:`DatabaseBackend` values.
    """
    return tuple(_DRIVER_REGISTRY.keys())
