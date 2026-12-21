"""Database connection factory.

This module is the **only** place in the codebase responsible for
constructing a :class:`~app.database.connection.DatabaseConnection`
from configuration. Mirrors ``app.providers.factory`` and
``app.storage.factory``: it builds the backend and returns it
un-connected — it never calls
:meth:`~app.database.connection.DatabaseConnection.connect` or
executes any statement.
"""

from __future__ import annotations

from typing import Optional

from app.config import Settings
from app.database.config import DatabaseConfig
from app.database.connection import DatabaseConnection


def create_database_connection(
    config: Optional[DatabaseConfig] = None,
    *,
    settings: Optional[Settings] = None,
) -> DatabaseConnection:
    """Construct an un-connected database connection.

    Args:
        config: Explicit configuration to use. When omitted, one is
            built via :meth:`~app.database.config.DatabaseConfig.from_settings`.
        settings: Optional settings instance forwarded to
            :meth:`~app.database.config.DatabaseConfig.from_settings`
            when ``config`` is omitted. Ignored if ``config`` is
            provided.

    Returns:
        An un-connected :class:`~app.database.connection.DatabaseConnection`.
        Callers are responsible for awaiting
        :meth:`~app.database.connection.DatabaseConnection.connect`
        before use.
    """
    resolved_config = config or DatabaseConfig.from_settings(settings)
    return DatabaseConnection(resolved_config)
