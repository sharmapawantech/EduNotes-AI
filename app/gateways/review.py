"""Review gateway — wraps the legacy ``flashcard_review.py`` module.

Isolates the spaced-repetition review engine behind a stable, async,
enterprise interface. Nothing outside this module may import
``flashcard_review`` directly.

``flashcard_review.py`` already exposes plain, non-interactive
functions (``connect_db``, ``get_due_cards``, ``update_progress``,
``get_stats``, ``get_day_stats``) guarded by
``if __name__ == "__main__":``. The interactive terminal loop
(``run_review``, ``print_card_front``/``print_card_back``, blocking
``input()`` calls) is a CLI concern and is deliberately never called
from this gateway — an enterprise backend records one review decision
per request, it does not drive a terminal session.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.gateways.base import BaseGateway
from app.gateways.exceptions import (
    GatewayExecutionError,
    GatewayInitializationError,
    GatewayValidationError,
    LegacyModuleError,
)
from app.gateways.types import (
    DayReviewStats,
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
    ReviewCard,
    ReviewGrade,
    ReviewOutcome,
    ReviewStats,
)

logger = logging.getLogger(__name__)


class ReviewGateway(BaseGateway[ReviewStats]):
    """Gateway wrapping the legacy spaced-repetition flashcard review engine."""

    def __init__(self) -> None:
        """Initialize gateway state; all configuration comes from the legacy module."""
        super().__init__(gateway_type=GatewayType.REVIEW)
        self._legacy_module: Any = None

    async def initialize(self) -> None:
        """Import the legacy ``flashcard_review`` module and verify connectivity.

        Raises:
            GatewayInitializationError: If the legacy module cannot be
                imported or the database connection fails.
        """
        try:
            from legacy_ai import flashcard_review as legacy_review
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'flashcard_review' module. Ensure "
                "legacy_ai/flashcard_review.py and its dependencies "
                "(psycopg2-binary) are installed and importable.",
                gateway_name=self.gateway_type.value,
            ) from exc

        try:
            from app.config import get_settings

            settings = get_settings()
            legacy_review.DB_CONFIG = {
                "host": settings.database.host,
                "port": int(settings.database.port),
                "database": settings.database.name,
                "user": settings.database.user,
                "password": settings.database.password.get_secret_value(),
            }
        except Exception:  # noqa: BLE001
            pass

        self._legacy_module = legacy_review

        try:
            conn = await asyncio.to_thread(legacy_review.connect_db)
            await asyncio.to_thread(conn.close)
        except ConnectionError as exc:
            raise GatewayInitializationError(
                f"Review gateway could not connect to the database: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._initialized = True
        logger.info("ReviewGateway initialized.")

    async def validate(self, **kwargs: Any) -> None:
        """Validate review input.

        Args:
            **kwargs: Expects either a review submission
                (``card_id``, ``grade``) or a due-cards request
                (``day``, ``limit``).

        Raises:
            GatewayValidationError: If a provided value is out of
                range.
        """
        day = kwargs.get("day")
        if day is not None and (not isinstance(day, int) or day < 1):
            raise GatewayValidationError(
                "day must be a positive integer.", gateway_name=self.gateway_type.value
            )
        limit = kwargs.get("limit")
        if limit is not None and (not isinstance(limit, int) or limit < 1):
            raise GatewayValidationError(
                "limit must be a positive integer.",
                gateway_name=self.gateway_type.value,
            )
        card_id = kwargs.get("card_id")
        if card_id is not None and (not isinstance(card_id, int) or card_id < 1):
            raise GatewayValidationError(
                "card_id must be a positive integer.",
                gateway_name=self.gateway_type.value,
            )

    async def execute(self, **kwargs: Any) -> ReviewStats:
        """Generic entry point delegating to :meth:`get_stats`.

        Args:
            **kwargs: Ignored; overall stats take no parameters.

        Returns:
            The normalized overall review statistics.
        """
        del kwargs
        return await self.get_stats()

    async def get_due_cards(
        self, *, day: int | None = None, show_all: bool = False
    ) -> tuple[ReviewCard, ...]:
        """Fetch flashcards currently due for review.

        Args:
            day: Restrict to a specific course day.
            show_all: Whether to return up to 50 due cards instead of
                the default 20, mirroring the legacy CLI's ``--all``
                flag.

        Returns:
            The normalized due cards, in the legacy engine's priority
            order (new, then learning, ordered by due date).

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If ``day`` is invalid.
        """
        self._ensure_initialized()
        await self.validate(day=day)

        module = self._legacy_module
        limit = 50 if show_all else 20
        conn = await asyncio.to_thread(module.connect_db)
        try:
            raw_cards = await asyncio.to_thread(module.get_due_cards, conn, day, limit)
        finally:
            await asyncio.to_thread(conn.close)

        try:
            return tuple(
                ReviewCard(
                    card_id=card["id"],
                    front=card["front"],
                    back=card["back"],
                    card_type=card["type"],
                    difficulty=card["difficulty"],
                    source=card["source"],
                    status=card["status"],
                )
                for card in raw_cards
            )
        except KeyError as exc:
            raise GatewayExecutionError(
                f"Legacy review engine returned an unexpected card shape: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

    async def submit_review(self, *, card_id: int, grade: ReviewGrade) -> ReviewOutcome:
        """Record a single flashcard review decision.

        Args:
            card_id: Identifier of the reviewed flashcard.
            grade: The self-assessed recall grade.

        Returns:
            The normalized review outcome.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If ``card_id`` is invalid.
            LegacyModuleError: If the card cannot be found or the
                update fails.
        """
        self._ensure_initialized()
        await self.validate(card_id=card_id)

        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            card = await asyncio.to_thread(self._find_card_sync, conn, card_id)
            if card is None:
                raise LegacyModuleError(
                    f"No flashcard found with id {card_id}.",
                    gateway_name=self.gateway_type.value,
                )
            await asyncio.to_thread(module.update_progress, conn, card, grade.value)
        finally:
            await asyncio.to_thread(conn.close)

        next_review_at = _utc_now() + module.INTERVALS[grade.value]
        return ReviewOutcome(
            card_id=card_id,
            grade=grade,
            new_status=module.STATUS_MAP[grade.value],
            next_review_at=next_review_at,
        )

    def _find_card_sync(self, conn: Any, card_id: int) -> dict[str, Any] | None:
        """Look up a single flashcard's current progress row shape.

        Reconstructs the same dict shape ``get_due_cards`` produces
        (``id``, ``progress_id``, etc.) so it can be passed straight
        into the legacy ``update_progress`` function unchanged.

        Args:
            conn: An open ``psycopg2`` connection.
            card_id: Identifier of the flashcard to look up.

        Returns:
            The card dict, or ``None`` if no flashcard exists with
            this id.
        """
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT f.id, f.front, f.back, f.type, f.difficulty,
                       f.chunk_source,
                       COALESCE(fp.status, 'new') AS status,
                       COALESCE(fp.ease, 'again') AS ease,
                       fp.id AS progress_id
                FROM flashcards f
                LEFT JOIN flashcard_progress fp ON fp.card_id = f.id
                WHERE f.id = %s;
                """,
                (card_id,),
            )
            row = cursor.fetchone()
        finally:
            cursor.close()

        if row is None:
            return None
        return {
            "id": row[0],
            "front": row[1],
            "back": row[2],
            "type": row[3],
            "difficulty": row[4],
            "source": row[5],
            "status": row[6],
            "ease": row[7],
            "progress_id": row[8],
        }

    async def get_stats(self) -> ReviewStats:
        """Fetch overall and per-source review progress statistics.

        Returns:
            The normalized review statistics.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
        """
        self._ensure_initialized()
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            overall = await asyncio.to_thread(module.get_stats, conn)
            by_source = await asyncio.to_thread(module.get_day_stats, conn)
        finally:
            await asyncio.to_thread(conn.close)

        return ReviewStats(
            total_cards=overall["total"],
            new_cards=overall["new"],
            learning_cards=overall["learning"],
            mastered_cards=overall["mastered"],
            due_now_cards=overall["due_now"],
            by_source=tuple(
                DayReviewStats(
                    source=entry["source"],
                    total_cards=entry["total"],
                    mastered_cards=entry["mastered"],
                )
                for entry in by_source
            ),
        )

    async def health_check(self) -> GatewayHealth:
        """Report whether the legacy module is importable and the database reachable.

        Returns:
            The gateway's current health status.
        """
        if not self._initialized or self._legacy_module is None:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        try:
            conn = await asyncio.to_thread(self._legacy_module.connect_db)
            await asyncio.to_thread(conn.close)
        except ConnectionError as exc:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail=f"Database unreachable: {exc}",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
        )

    async def shutdown(self) -> None:
        """Release the reference to the legacy module."""
        self._legacy_module = None
        self._initialized = False
        logger.info("ReviewGateway shut down.")


def _utc_now():
    """Return the current UTC timestamp.

    Local helper (rather than importing at module scope) kept trivial
    on purpose — see :mod:`app.gateways.types` for the canonical
    ``_utc_now`` used across normalized result construction.

    Returns:
        The current timezone-aware UTC ``datetime``.
    """
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)
