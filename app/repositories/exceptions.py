"""Custom exceptions for the repository layer.

Every error raised anywhere inside ``app.repositories`` must be an
instance of :class:`RepositoryError` (or one of its subclasses) so
that Service Layer code can catch persistence failures with a single,
predictable exception family instead of depending on ``sqlalchemy``
exception types directly. Mirrors ``app.database.exceptions``,
``app.providers.exceptions``, and ``app.storage.exceptions`` in
structure.

``TransactionError`` here intentionally shares its name with
``app.database.exceptions.TransactionError``. This is deliberate: it
is the same *concept* (a unit-of-work commit/rollback failure) raised
at the repository/unit-of-work boundary rather than the raw session
boundary. Callers should import it as
``app.repositories.exceptions.TransactionError`` (or via this
package's re-export) rather than mixing the two namespaces with a
bare ``from ... import *``.
"""

from __future__ import annotations

from typing import Any, Optional


class RepositoryError(Exception):
    """Base class for every exception raised by the repository layer.

    Attributes:
        message: Human-readable description of the failure.
        entity_name: Optional name of the entity/model involved, if
            known.
    """

    def __init__(self, message: str, *, entity_name: Optional[str] = None) -> None:
        """Initialize the exception.

        Args:
            message: Human-readable description of the failure.
            entity_name: Optional name of the entity/model involved.
        """
        self.message = message
        self.entity_name = entity_name
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Build the final exception message, including entity context.

        Returns:
            The formatted message string.
        """
        if self.entity_name:
            return f"[{self.entity_name}] {self.message}"
        return self.message


class EntityNotFoundError(RepositoryError):
    """Raised when a lookup by identifier finds no matching row.

    Attributes:
        entity_id: The identifier that was searched for.
    """

    def __init__(
        self,
        entity_name: str,
        entity_id: Any,
        *,
        message: Optional[str] = None,
    ) -> None:
        """Initialize the exception.

        Args:
            entity_name: Name of the entity/model that was queried.
            entity_id: The identifier that could not be found.
            message: Optional override for the human-readable message.
        """
        self.entity_id = entity_id
        resolved_message = message or f"No entity found with id={entity_id!r}."
        super().__init__(resolved_message, entity_name=entity_name)


class DuplicateEntityError(RepositoryError):
    """Raised when a write would violate a uniqueness constraint.

    Typically raised when the underlying database reports an
    integrity/uniqueness violation (e.g. a duplicate email, filename,
    or natural key) while persisting an entity.
    """


class TransactionError(RepositoryError):
    """Raised when a unit of work cannot commit, roll back, or close cleanly."""


class InvalidFilterError(RepositoryError):
    """Raised when a query/filter references a field the model does not define.

    This is a repository-layer validation of *persistence* concerns
    only (does this column exist on this mapped entity?) — it is not
    business validation, which remains a Service Layer concern.
    """
