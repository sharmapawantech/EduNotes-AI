"""Custom exceptions for the database infrastructure layer.

Every error raised anywhere inside ``app.database`` must be an instance
of :class:`DatabaseError` (or one of its subclasses) so that calling
code can catch database-layer failures with a single, predictable
exception type instead of depending on ``sqlalchemy`` exception types
directly. Mirrors ``app.providers.exceptions``, ``app.storage.exceptions``,
and ``app.pipelines.exceptions`` in structure.

Two names here (:class:`ConnectionError` and :class:`IntegrityError`)
intentionally shadow built-in/SQLAlchemy names *within this module's
namespace only*. This was an explicit naming requirement for this
phase; callers should import them as ``app.database.exceptions.ConnectionError``
(or via the package's ``app.database`` re-export) rather than a bare
``from app.database.exceptions import *``, which would shadow the
built-in ``ConnectionError`` in the importing module too.
"""

from __future__ import annotations

from typing import Optional


class DatabaseError(Exception):
    """Base class for every exception raised by the database layer.

    Attributes:
        message: Human-readable description of the failure.
        backend_name: Optional name of the database backend involved,
            if known.
    """

    def __init__(self, message: str, *, backend_name: Optional[str] = None) -> None:
        """Initialize the exception.

        Args:
            message: Human-readable description of the failure.
            backend_name: Optional name of the database backend
                involved.
        """
        self.message = message
        self.backend_name = backend_name
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Build the final exception message, including backend context.

        Returns:
            The formatted message string.
        """
        if self.backend_name:
            return f"[{self.backend_name}] {self.message}"
        return self.message


class ConfigurationError(DatabaseError):
    """Raised when database configuration is missing or invalid.

    Examples include an unsupported backend, a malformed connection
    URL, or missing required credentials.
    """


class InitializationError(DatabaseError):
    """Raised when the database manager fails to initialize.

    This covers engine construction failures and startup connectivity
    checks, before the manager is considered ready for use.
    """


class ConnectionError(DatabaseError):  # noqa: A001 - intentional, see module docstring
    """Raised when establishing or using a database connection fails."""


class TransactionError(DatabaseError):
    """Raised when a transaction cannot be begun, committed, or rolled back."""


class MigrationError(DatabaseError):
    """Raised when schema migration tooling reports a failure.

    This layer does not execute migrations itself (see
    ``app/database/migrations/``, intentionally empty in this phase);
    this exception exists so future migration tooling has a
    layer-consistent error type to raise into.
    """


class IntegrityError(DatabaseError):  # noqa: A001 - intentional, see module docstring
    """Raised when a database operation violates a schema constraint."""


class QueryError(DatabaseError):
    """Raised when executing a query fails for a reason other than integrity.

    This layer does not define business queries itself; this
    exception exists for the infrastructure-level statements this
    layer *does* run (e.g. health-check pings) and for future
    repository code built on top of this layer to reuse.
    """
