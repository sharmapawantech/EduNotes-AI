"""Flashcards gateway — wraps the legacy ``flashcard_generator.py`` module.

Isolates the AI-powered flashcard generator (transcript chunk → Groq
generation → PostgreSQL persistence) behind a stable, async,
enterprise interface. Nothing outside this module may import
``flashcard_generator`` directly.

``flashcard_generator.py`` already exposes plain functions
(``connect_db``, ``setup_tables``, ``get_chunk_files``, ``load_chunk``,
``get_video_id``, ``already_generated``, ``generate_flashcards_ai``,
``save_flashcards``) guarded by ``if __name__ == "__main__":``, so no
legacy modification was required for this gateway.

``save_flashcards`` intentionally returns only a count (it is a batch
insert helper), not the persisted rows. To normalize a
:class:`~app.gateways.types.Flashcard` per card — including its
database id — this gateway reads the rows it just inserted back with
a plain ``SELECT`` scoped to the chunk's ``chunk_source``. This is a
read-only lookup against the exact schema
``flashcard_generator.CREATE_FLASHCARDS_TABLE`` defines; it contains
no AI logic and duplicates no part of the generation algorithm.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from app.gateways.base import BaseGateway
from app.gateways.exceptions import (
    GatewayInitializationError,
    GatewayValidationError,
    LegacyModuleError,
)
from app.gateways.types import (
    Flashcard,
    FlashcardGenerationResult,
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
)

logger = logging.getLogger(__name__)


class FlashcardsGateway(BaseGateway[FlashcardGenerationResult]):
    """Gateway wrapping the legacy AI flashcard generator."""

    def __init__(self) -> None:
        """Initialize gateway state; all configuration comes from the legacy module."""
        super().__init__(gateway_type=GatewayType.FLASHCARDS)
        self._legacy_module: Any = None
        self._groq_client: Any = None

    async def initialize(self) -> None:
        """Import the legacy module, prepare its tables, and construct its Groq client.

        Raises:
            GatewayInitializationError: If the legacy module cannot be
                imported or the database connection fails.
        """
        try:
            from legacy_ai import flashcard_generator as legacy_flashcards
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'flashcard_generator' module. Ensure "
                "legacy_ai/flashcard_generator.py and its dependencies (groq, "
                "psycopg2-binary) are installed and importable.",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._legacy_module = legacy_flashcards

        try:
            await asyncio.to_thread(self._prepare_sync)
        except ConnectionError as exc:
            raise GatewayInitializationError(
                f"Flashcards gateway could not connect to the database: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._initialized = True
        logger.info("FlashcardsGateway initialized.")

    def _prepare_sync(self) -> None:
        """Synchronous setup: sync settings, connect, ensure tables, construct the Groq client."""
        module = self._legacy_module
        try:
            from app.config import get_settings

            settings = get_settings()
            module.DB_CONFIG = {
                "host": settings.database.host,
                "port": int(settings.database.port),
                "database": settings.database.name,
                "user": settings.database.user,
                "password": settings.database.password.get_secret_value(),
            }
            api_key = settings.llm.api_key.get_secret_value()
            if api_key:
                module.GROQ_API_KEY = api_key
            module.GROQ_MODEL = settings.llm.model
        except Exception:  # noqa: BLE001 - fall back to env/defaults if settings unavailable
            api_key = getattr(module, "GROQ_API_KEY", None)

        conn = module.connect_db()
        try:
            module.setup_tables(conn)
        finally:
            conn.close()
        self._groq_client = (
            module.Groq(api_key=api_key)
            if api_key and "replace-with" not in api_key
            else None
        )

    async def validate(self, **kwargs: Any) -> None:
        """Validate flashcard-generation input.

        Args:
            **kwargs: Expects ``day`` and/or ``video_number``
                (optional legacy filters) or ``video_id`` (EduNotes
                per-video path).

        Raises:
            GatewayValidationError: If a provided filter is not a
                positive integer, or matches no chunk files.
        """
        video_id = kwargs.get("video_id")
        if video_id is not None:
            if isinstance(video_id, bool) or not isinstance(video_id, int) or video_id < 1:
                raise GatewayValidationError(
                    "video_id must be a positive integer.",
                    gateway_name=self.gateway_type.value,
                )
            if kwargs.get("day") is not None or kwargs.get("video_number") is not None:
                raise GatewayValidationError(
                    "video_id cannot be combined with day/video_number.",
                    gateway_name=self.gateway_type.value,
                )
            try:
                _, data = self._legacy_module.load_video_chunk(video_id)
            except (FileNotFoundError, ValueError) as exc:
                raise GatewayValidationError(
                    f"No usable transcript for video {video_id}: {exc}",
                    gateway_name=self.gateway_type.value,
                ) from exc
            if not data.get("segments"):
                raise GatewayValidationError(
                    f"Video {video_id} has no transcript segments to build flashcards from.",
                    gateway_name=self.gateway_type.value,
                )
            return

        day = kwargs.get("day")
        video_number = kwargs.get("video_number")
        for name, value in (("day", day), ("video_number", video_number)):
            if value is not None and (not isinstance(value, int) or value < 1):
                raise GatewayValidationError(
                    f"{name} must be a positive integer.",
                    gateway_name=self.gateway_type.value,
                )
        chunk_files = self._legacy_module.get_chunk_files(day, video_number)
        if not chunk_files:
            raise GatewayValidationError(
                f"No transcript chunk files matched day={day}, "
                f"video_number={video_number}.",
                gateway_name=self.gateway_type.value,
            )

    async def execute(self, **kwargs: Any) -> FlashcardGenerationResult:
        """Generic entry point delegating to :meth:`generate_flashcards`.

        Args:
            **kwargs: Forwarded to :meth:`generate_flashcards`.

        Returns:
            The normalized flashcard-generation result.
        """
        return await self.generate_flashcards(**kwargs)

    async def generate_flashcards(
        self,
        *,
        day: int | None = None,
        video_number: int | None = None,
        video_id: int | None = None,
        force: bool = False,
    ) -> FlashcardGenerationResult:
        """Generate flashcards for one or more transcript chunks.

        Args:
            day: Restrict generation to a specific course day.
            video_number: Restrict generation to a specific video
                within ``day``.
            video_id: Generate for exactly one EduNotes video (reads
                ``chunks/video_{video_id}.json``; cards are stored with
                ``flashcards.video_id`` set). Cannot be combined with
                ``day``/``video_number``.
            force: Whether to regenerate flashcards for chunks that
                already have some.

        Returns:
            The normalized flashcard-generation result.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If the filters match no chunk
                files.
        """
        self._ensure_initialized()
        if video_id is not None:
            # validate() also rejects video_id combined with day/video_number.
            await self.validate(video_id=video_id, day=day, video_number=video_number)
            return await self._generate_video_flashcards(video_id=video_id, force=force)
        await self.validate(day=day, video_number=video_number)

        module = self._legacy_module
        chunk_files: list[Path] = module.get_chunk_files(day, video_number)

        conn = await asyncio.to_thread(module.connect_db)
        try:
            all_cards: list[Flashcard] = []
            processed = 0
            skipped = 0

            for chunk_path in chunk_files:
                cards, was_skipped = await asyncio.to_thread(
                    self._process_chunk_sync, conn, chunk_path, force
                )
                if was_skipped:
                    skipped += 1
                else:
                    processed += 1
                    all_cards.extend(cards)
        finally:
            await asyncio.to_thread(conn.close)

        return FlashcardGenerationResult(
            cards=tuple(all_cards),
            processed_file_count=processed,
            skipped_file_count=skipped,
        )

    async def _generate_video_flashcards(
        self, *, video_id: int, force: bool
    ) -> FlashcardGenerationResult:
        """Generate (or reuse) the flashcards of one EduNotes video.

        Reuses the legacy ``generate_flashcards_ai`` algorithm. Generation
        happens BEFORE any database write, and the write itself is a single
        transaction that replaces only this video's cards — a failed
        regeneration leaves the previous cards intact, and other videos'
        cards are never touched.

        Raises:
            GatewayValidationError: Unknown video or unusable transcript.
            LegacyModuleError: The AI produced no valid cards (the actual
                reason is included in the message).
        """
        await self.validate(video_id=video_id)
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            if not await asyncio.to_thread(module.video_exists, conn, video_id):
                raise GatewayValidationError(
                    f"Video {video_id} does not exist.", gateway_name=self.gateway_type.value
                )
            existing = await asyncio.to_thread(module.fetch_video_flashcards, conn, video_id)
            if existing and not force:
                return FlashcardGenerationResult(
                    cards=self._to_cards(existing),
                    processed_file_count=0,
                    skipped_file_count=1,
                    video_id=video_id,
                    reused=True,
                )

            # End the read-only transaction before the slow AI call.
            await asyncio.to_thread(conn.rollback)
            _, data = await asyncio.to_thread(module.load_video_chunk, video_id)
            title = data.get("title") or data.get("filename") or f"video_{video_id}"
            if self._groq_client is None:
                raise LegacyModuleError(
                    "LLM API key is not configured. Set LLM__API_KEY to generate flashcards.",
                    gateway_name=self.gateway_type.value,
                )
            errors: list[str] = []
            try:
                raw_cards = await asyncio.to_thread(
                    module.generate_flashcards_ai, title, data.get("segments", []), self._groq_client, errors
                )
            except Exception as exc:  # noqa: BLE001 - normalize any legacy failure
                raise LegacyModuleError(
                    f"Legacy flashcard engine failed for video {video_id}: {exc}",
                    gateway_name=self.gateway_type.value,
                ) from exc
            if not raw_cards:
                reason = "; ".join(errors) or "the model returned no valid cards"
                raise LegacyModuleError(
                    f"Flashcard generation for video {video_id} failed: {reason}",
                    gateway_name=self.gateway_type.value,
                )

            _, created = await asyncio.to_thread(
                module.save_video_flashcards, conn, video_id, raw_cards, bool(existing)
            )
            stored = await asyncio.to_thread(module.fetch_video_flashcards, conn, video_id)
        finally:
            await asyncio.to_thread(conn.close)

        return FlashcardGenerationResult(
            cards=self._to_cards(stored),
            processed_file_count=1 if created else 0,
            skipped_file_count=0 if created else 1,
            video_id=video_id,
            reused=not created,
        )

    async def fetch_video_flashcards(self, *, video_id: int) -> FlashcardGenerationResult:
        """Read a video's stored flashcards without generating anything."""
        self._ensure_initialized()
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            stored = await asyncio.to_thread(module.fetch_video_flashcards, conn, video_id)
        finally:
            await asyncio.to_thread(conn.close)
        return FlashcardGenerationResult(
            cards=self._to_cards(stored),
            processed_file_count=0,
            skipped_file_count=0,
            video_id=video_id,
            reused=True,
        )

    @staticmethod
    def _to_cards(rows: list[dict[str, Any]]) -> tuple[Flashcard, ...]:
        return tuple(
            Flashcard(
                card_id=r["id"],
                front=r["front"],
                back=r["back"],
                card_type=r["type"],
                difficulty=r["difficulty"],
                source=r["chunk_source"],
            )
            for r in rows
        )

    def _process_chunk_sync(
        self, conn: Any, chunk_path: Path, force: bool
    ) -> tuple[list[Flashcard], bool]:
        """Generate and persist flashcards for a single chunk file.

        Args:
            conn: An open ``psycopg2`` connection.
            chunk_path: Path of the chunk JSON file to process.
            force: Whether to regenerate even if flashcards already
                exist for this chunk.

        Returns:
            A tuple of ``(normalized_cards, was_skipped)``. When
            ``was_skipped`` is ``True``, ``normalized_cards`` is empty.

        Raises:
            LegacyModuleError: If the legacy AI call raises
                unexpectedly.
        """
        module = self._legacy_module
        chunk_source = str(chunk_path.relative_to(module.BASE_DIR))

        if not force and module.already_generated(conn, chunk_source):
            return [], True

        data = module.load_chunk(chunk_path)
        title = data.get("filename", chunk_path.stem)
        segments = data.get("segments", [])
        if not segments:
            return [], True

        video_id = module.get_video_id(conn, chunk_source)

        try:
            raw_cards = module.generate_flashcards_ai(title, segments, self._groq_client)
        except Exception as exc:  # noqa: BLE001 - normalize any legacy failure
            raise LegacyModuleError(
                f"Legacy flashcard engine failed for {chunk_source}: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        if not raw_cards:
            return [], True

        module.save_flashcards(conn, raw_cards, chunk_source, video_id)
        return self._fetch_generated_cards(conn, chunk_source), False

    def _fetch_generated_cards(self, conn: Any, chunk_source: str) -> list[Flashcard]:
        """Read the flashcards just persisted for a chunk back out of the database.

        Args:
            conn: An open ``psycopg2`` connection.
            chunk_source: The ``chunk_source`` value the cards were
                saved under.

        Returns:
            The normalized flashcards for ``chunk_source``, in
            insertion order.
        """
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT id, front, back, type, difficulty
                FROM flashcards
                WHERE chunk_source = %s
                ORDER BY id;
                """,
                (chunk_source,),
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()

        return [
            Flashcard(
                card_id=row[0],
                front=row[1],
                back=row[2],
                card_type=row[3],
                difficulty=row[4],
                source=chunk_source,
            )
            for row in rows
        ]

    async def health_check(self) -> GatewayHealth:
        """Report whether the legacy module and Groq client are ready.

        Returns:
            The gateway's current health status.
        """
        if not self._initialized:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        if self._groq_client is None:
            return GatewayHealth(
                status=GatewayHealthStatus.DEGRADED,
                gateway_type=self.gateway_type,
                detail="LLM API key is not configured; flashcard generation unavailable.",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
        )

    async def shutdown(self) -> None:
        """Release the reference to the legacy module and Groq client."""
        self._groq_client = None
        self._legacy_module = None
        self._initialized = False
        logger.info("FlashcardsGateway shut down.")
