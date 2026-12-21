"""Transaction lifecycle management.

``TransactionManager`` wraps a single ``AsyncSession``'s begin/commit/
rollback lifecycle, including nested transactions (savepoints), and
reports what happened as an immutable
:class:`~app.database.types.TransactionResult`. It contains no
knowledge of what statements run inside the transaction — that is
business/repository code, out of scope for this layer.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError as SqlAlchemyIntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction

from app.database.exceptions import IntegrityError as DatabaseIntegrityError
from app.database.exceptions import TransactionError
from app.database.types import TransactionResult, TransactionState


def _utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``.

    Returns:
        The current UTC timestamp.
    """
    return datetime.now(timezone.utc)


class TransactionManager:
    """Manages the begin/commit/rollback lifecycle for one session.

    Attributes:
        session: The session this manager controls transactions for.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Bind this manager to a session.

        Args:
            session: The ``AsyncSession`` to manage transactions for.
        """
        self.session = session
        self._transaction_id: Optional[str] = None
        self._started_at: Optional[datetime] = None
        self._savepoints: list[tuple[str, AsyncSessionTransaction]] = []

    async def begin(self) -> TransactionResult:
        """Start a new top-level transaction.

        Returns:
            A result with state ``ACTIVE``.

        Raises:
            TransactionError: If a transaction is already active on
                this session, or if beginning fails.
        """
        if self.session.in_transaction():
            raise TransactionError(
                "A transaction is already active on this session."
            )
        try:
            await self.session.begin()
        except Exception as exc:
            raise TransactionError(f"Failed to begin transaction: {exc}") from exc

        self._transaction_id = str(uuid.uuid4())
        self._started_at = _utc_now()
        self._savepoints.clear()
        return TransactionResult(
            transaction_id=self._transaction_id,
            state=TransactionState.ACTIVE,
            started_at=self._started_at,
            completed_at=self._started_at,
        )

    async def commit(self) -> TransactionResult:
        """Commit the active transaction.

        Returns:
            A result with state ``COMMITTED``.

        Raises:
            TransactionError: If no transaction is active, or if the
                commit fails for a non-integrity reason.
            DatabaseIntegrityError: If the commit fails due to a
                constraint violation.
        """
        self._require_active_transaction()
        try:
            await self.session.commit()
        except SqlAlchemyIntegrityError as exc:
            await self.session.rollback()
            raise DatabaseIntegrityError(f"Commit violated a constraint: {exc}") from exc
        except Exception as exc:
            raise TransactionError(f"Failed to commit transaction: {exc}") from exc

        return self._result(TransactionState.COMMITTED)

    async def rollback(self) -> TransactionResult:
        """Roll back the active transaction.

        Returns:
            A result with state ``ROLLED_BACK``.

        Raises:
            TransactionError: If no transaction is active, or if the
                rollback itself fails.
        """
        self._require_active_transaction()
        try:
            await self.session.rollback()
        except Exception as exc:
            raise TransactionError(f"Failed to roll back transaction: {exc}") from exc

        return self._result(TransactionState.ROLLED_BACK)

    async def savepoint(self, name: Optional[str] = None) -> TransactionResult:
        """Start a nested transaction (savepoint) within the active transaction.

        Args:
            name: Optional savepoint name. A UUID-derived name is
                generated when omitted.

        Returns:
            A result with state ``ACTIVE`` and ``savepoint_name`` set.

        Raises:
            TransactionError: If no top-level transaction is active,
                or if starting the savepoint fails.
        """
        self._require_active_transaction()
        savepoint_name = name or f"sp_{uuid.uuid4().hex[:8]}"
        try:
            nested = await self.session.begin_nested()
        except Exception as exc:
            raise TransactionError(
                f"Failed to create savepoint '{savepoint_name}': {exc}"
            ) from exc
        self._savepoints.append((savepoint_name, nested))

        now = _utc_now()
        return TransactionResult(
            transaction_id=self._transaction_id or str(uuid.uuid4()),
            state=TransactionState.ACTIVE,
            started_at=now,
            completed_at=now,
            savepoint_name=savepoint_name,
        )

    async def rollback_to_savepoint(self, name: Optional[str] = None) -> TransactionResult:
        """Roll back to a specific (or the most recent) savepoint.

        Args:
            name: Name of the savepoint to roll back to, as returned in
                a prior :meth:`savepoint` result. Defaults to the most
                recently created savepoint.

        Returns:
            A result with state ``ROLLED_BACK`` and ``savepoint_name``
            set. The outer transaction remains active.

        Raises:
            TransactionError: If no savepoint is active, ``name`` does
                not match any tracked savepoint, or the rollback
                itself fails.
        """
        savepoint_name, nested = self._pop_savepoint(name)
        try:
            await nested.rollback()
        except Exception as exc:
            raise TransactionError(
                f"Failed to roll back to savepoint '{savepoint_name}': {exc}"
            ) from exc

        now = _utc_now()
        return TransactionResult(
            transaction_id=self._transaction_id or str(uuid.uuid4()),
            state=TransactionState.ROLLED_BACK,
            started_at=self._started_at or now,
            completed_at=now,
            savepoint_name=savepoint_name,
        )

    async def release_savepoint(self, name: Optional[str] = None) -> TransactionResult:
        """Release (commit into the parent scope) a specific or most recent savepoint.

        Args:
            name: Name of the savepoint to release. Defaults to the
                most recently created savepoint.

        Returns:
            A result with state ``COMMITTED`` and ``savepoint_name``
            set.

        Raises:
            TransactionError: If no savepoint is active, ``name`` does
                not match any tracked savepoint, or the release itself
                fails.
        """
        savepoint_name, nested = self._pop_savepoint(name)
        try:
            await nested.commit()
        except Exception as exc:
            raise TransactionError(
                f"Failed to release savepoint '{savepoint_name}': {exc}"
            ) from exc

        now = _utc_now()
        return TransactionResult(
            transaction_id=self._transaction_id or str(uuid.uuid4()),
            state=TransactionState.COMMITTED,
            started_at=self._started_at or now,
            completed_at=now,
            savepoint_name=savepoint_name,
        )

    def _pop_savepoint(
        self, name: Optional[str]
    ) -> tuple[str, AsyncSessionTransaction]:
        """Locate and remove a tracked savepoint from the stack.

        Args:
            name: Savepoint name to locate, or ``None`` for the most
                recently created one.

        Returns:
            The savepoint's name and its underlying nested transaction.

        Raises:
            TransactionError: If no savepoints are tracked, or
                ``name`` does not match any tracked savepoint.
        """
        if not self._savepoints:
            raise TransactionError("No active savepoint on this session.")
        if name is None:
            return self._savepoints.pop()
        for index, (sp_name, nested) in enumerate(self._savepoints):
            if sp_name == name:
                del self._savepoints[index]
                return sp_name, nested
        raise TransactionError(f"No active savepoint named '{name}'.")

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        """Context-manager wrapper: begin, then commit on success or roll back on error.

        Yields:
            The managed session, ready for use inside the ``with``
            block.

        Raises:
            TransactionError: Propagated from :meth:`begin` if a
                transaction cannot be started.
        """
        await self.begin()
        try:
            yield self.session
        except Exception:
            await self.rollback()
            raise
        else:
            await self.commit()

    def _require_active_transaction(self) -> None:
        """Ensure a transaction is currently active.

        Raises:
            TransactionError: If no transaction is active on the
                session.
        """
        if not self.session.in_transaction():
            raise TransactionError("No active transaction on this session.")

    def _result(self, state: TransactionState) -> TransactionResult:
        """Build a :class:`TransactionResult` for the current transaction.

        Args:
            state: The final state to report.

        Returns:
            The transaction result.
        """
        started_at = self._started_at or _utc_now()
        return TransactionResult(
            transaction_id=self._transaction_id or str(uuid.uuid4()),
            state=state,
            started_at=started_at,
            completed_at=_utc_now(),
        )
