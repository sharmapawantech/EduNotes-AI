"""Quiz gateway — wraps the legacy ``quiz_generator.py`` module.

Isolates the AI-powered day-wise MCQ quiz generator (FAISS context
retrieval → Groq generation → PostgreSQL persistence) behind a stable,
async, enterprise interface. Nothing outside this module may import
``quiz_generator`` directly.

``quiz_generator.py`` already exposes plain functions
(``connect_db``, ``setup_tables``, ``quiz_exists``, ``delete_quiz``,
``load_faiss``, ``get_day_context``, ``get_day_chunks``,
``generate_quiz_ai``, ``save_quiz``, ``get_available_days``) guarded
by ``if __name__ == "__main__":``, so no legacy modification was
required for this gateway.

One small addition lives in this file rather than in legacy code: a
read-only helper that fetches a *previously generated* quiz's rows
back out of the tables ``quiz_generator.py`` itself creates. The
legacy module's own reuse path (``process_day`` skipping regeneration)
only prints a message and returns nothing, so there is no existing
function to normalize output from when a caller asks for a quiz that
already exists. This helper runs a plain ``SELECT`` against the exact
schema ``quiz_generator.CREATE_QUESTIONS_TABLE`` defines — it contains
no AI logic and duplicates no part of the generation algorithm.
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
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
    QuizGenerationResult,
    QuizQuestion,
)

logger = logging.getLogger(__name__)

_OPTION_LETTERS = ("A", "B", "C", "D")


class QuizGateway(BaseGateway[QuizGenerationResult]):
    """Gateway wrapping the legacy day-wise MCQ quiz generator."""

    def __init__(self) -> None:
        """Initialize gateway state; all configuration comes from the legacy module."""
        super().__init__(gateway_type=GatewayType.QUIZ)
        self._legacy_module: Any = None
        self._embed_model: Any = None
        self._metadata: list[dict[str, Any]] = []
        self._groq_client: Any = None

    async def initialize(self) -> None:
        """Import the legacy module, prepare its tables, and load its FAISS metadata.

        Raises:
            GatewayInitializationError: If the legacy module cannot be
                imported, the database connection fails, or the FAISS
                index/metadata cannot be loaded.
        """
        try:
            from legacy_ai import quiz_generator as legacy_quiz
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'quiz_generator' module. Ensure "
                "legacy_ai/quiz_generator.py and its dependencies (groq, "
                "psycopg2-binary, faiss-cpu, sentence-transformers) are "
                "installed and importable.",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._legacy_module = legacy_quiz

        try:
            await asyncio.to_thread(self._prepare_sync)
        except ConnectionError as exc:
            raise GatewayInitializationError(
                f"Quiz gateway could not connect to the database: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._initialized = True
        logger.info("QuizGateway initialized (%d chunks loaded).", len(self._metadata))

    def _prepare_sync(self) -> None:
        """Synchronous setup: sync settings, connect, ensure tables, load embed model and FAISS metadata."""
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
            module.EMBED_MODEL = settings.embedding.model_name
            faiss_dir = settings.pipeline.faiss_index_dir
            module.FAISS_DIR = faiss_dir
            module.INDEX_PATH = faiss_dir / "video_index.faiss"
            module.METADATA_PATH = faiss_dir / "metadata.json"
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
        self._embed_model = None
        try:
            if getattr(module, "INDEX_PATH", None) and module.INDEX_PATH.exists():
                self._embed_model = module.SentenceTransformer(module.EMBED_MODEL)
                _, self._metadata = module.load_faiss(self._embed_model)
            else:
                self._metadata = []
        except FileNotFoundError:
            # The FAISS metadata only serves the legacy day-based path. The
            # per-video path reads chunks/video_{id}.json directly, so a
            # missing index must not stop video quizzes from working.
            logger.warning("FAISS index/metadata not found; day-based quizzes unavailable.")
            self._metadata = []

    async def validate(self, **kwargs: Any) -> None:
        """Validate quiz-generation input.

        Args:
            **kwargs: Expects ``day`` (legacy) or ``video_id``
                (EduNotes per-video path).

        Raises:
            GatewayValidationError: If ``day``/``video_id`` is not a
                positive integer, or has no chunks/transcript available.
        """
        video_id = kwargs.get("video_id")
        if video_id is not None:
            if isinstance(video_id, bool) or not isinstance(video_id, int) or video_id < 1:
                raise GatewayValidationError(
                    "video_id must be a positive integer.",
                    gateway_name=self.gateway_type.value,
                )
            try:
                context = self._legacy_module.get_video_context(video_id)
            except (FileNotFoundError, ValueError) as exc:
                raise GatewayValidationError(
                    f"No usable transcript for video {video_id}: {exc}",
                    gateway_name=self.gateway_type.value,
                ) from exc
            if not context.strip():
                raise GatewayValidationError(
                    f"Video {video_id} has no transcript text to build a quiz from.",
                    gateway_name=self.gateway_type.value,
                )
            return

        day = kwargs.get("day")
        if not isinstance(day, int) or day < 1:
            raise GatewayValidationError(
                "day must be a positive integer.",
                gateway_name=self.gateway_type.value,
            )
        available_days = self._legacy_module.get_available_days(self._metadata)
        if day not in available_days:
            raise GatewayValidationError(
                f"No transcript chunks found for day {day}. Available days: "
                f"{available_days}",
                gateway_name=self.gateway_type.value,
            )

    async def execute(self, **kwargs: Any) -> QuizGenerationResult:
        """Generic entry point delegating to :meth:`generate_quiz`.

        Args:
            **kwargs: Forwarded to :meth:`generate_quiz`.

        Returns:
            The normalized quiz-generation result.
        """
        return await self.generate_quiz(**kwargs)


    async def generate_quiz(
        self,
        *,
        day: int | None = None,
        video_id: int | None = None,
        force: bool = False,
    ) -> QuizGenerationResult:
        """Generate or reuse an MCQ quiz for a course day or EduNotes video.

        Exactly one of `day` or `video_id` must be provided.
        """

        self._ensure_initialized()

        # Require exactly one input.
        if (day is None) == (video_id is None):
            raise GatewayValidationError(
                "Provide exactly one of day or video_id.",
                gateway_name=self.gateway_type.value,
            )

        # EduNotes per-video generation path.
        if video_id is not None:
            return await self._generate_video_quiz(
                video_id=video_id,
                force=force,
            )

        # Explicitly narrow day from int | None to int.
        if day is None:
            raise GatewayValidationError(
                "Provide exactly one of day or video_id.",
                gateway_name=self.gateway_type.value,
            )

        # Legacy day-based generation path.
        await self.validate(day=day)

        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)

        try:
            already_exists = await asyncio.to_thread(
                module.quiz_exists,
                conn,
                day,
            )

            if already_exists and not force:
                result = await asyncio.to_thread(
                    self._fetch_existing_quiz,
                    conn,
                    day,
                )

                if result is not None:
                    return result

                # Quiz was removed between existence check and retrieval.
                already_exists = False

            if already_exists and force:
                await asyncio.to_thread(module.delete_quiz, conn, day)

            context = await asyncio.to_thread(
                module.get_day_context,
                day,
                self._metadata,
            )

            if not context:
                raise LegacyModuleError(
                    f"No transcript context available for day {day}.",
                    gateway_name=self.gateway_type.value,
                )

            raw_questions = await asyncio.to_thread(
                module.generate_quiz_ai,
                day,
                context,
                self._groq_client,
            )

            if not raw_questions:
                raise LegacyModuleError(
                    "Legacy quiz engine generated zero valid questions.",
                    gateway_name=self.gateway_type.value,
                )

            quiz_id = await asyncio.to_thread(
                module.save_quiz,
                conn,
                day,
                raw_questions,
            )

        finally:
            await asyncio.to_thread(conn.close)

        return QuizGenerationResult(
            day=day,
            quiz_id=quiz_id,
            title=f"Day {day} Assessment Quiz",
            questions=tuple(
                self._normalize_question(question)
                for question in raw_questions
            ),
            was_regenerated=already_exists,
        )

    async def _generate_video_quiz(self, *, video_id: int, force: bool) -> QuizGenerationResult:
        """Generate (or reuse) the quiz of one EduNotes video.

        Reuses the legacy ``generate_quiz_ai`` algorithm; only the data
        selection (this video's transcript) and persistence (``video_id``
        link, negative ``day`` key) differ from the day-based path.
        """
        await self.validate(video_id=video_id)
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            if not await asyncio.to_thread(module.video_exists, conn, video_id):
                raise GatewayValidationError(
                    f"Video {video_id} does not exist.", gateway_name=self.gateway_type.value
                )
            existing = await asyncio.to_thread(module.fetch_video_quiz, conn, video_id)
            if existing is not None and not force:
                return self._video_result(video_id, existing, was_regenerated=False, reused=True)

            # End the read-only transaction so the connection is not left
            # "idle in transaction" while the (slow) AI call runs.
            await asyncio.to_thread(conn.rollback)
            context = await asyncio.to_thread(module.get_video_context, video_id)
            errors: list[str] = []
            if self._groq_client is None:
                raise LegacyModuleError(
                    "LLM API key is not configured. Set LLM__API_KEY to generate quizzes.",
                    gateway_name=self.gateway_type.value,
                )
            raw_questions = await asyncio.to_thread(
                module.generate_quiz_ai,
                module.video_quiz_day(video_id),
                context,
                self._groq_client,
                f"Video {video_id}",
                errors,
            )
            if not raw_questions:
                reason = "; ".join(errors) or "the model returned no valid questions"
                raise LegacyModuleError(
                    f"Quiz generation for video {video_id} failed: {reason}",
                    gateway_name=self.gateway_type.value,
                )

            quiz_id, created = await asyncio.to_thread(
                module.save_video_quiz, conn, video_id, raw_questions, f"Video {video_id} Quiz", existing is not None
            )
            stored = await asyncio.to_thread(module.fetch_video_quiz, conn, video_id)
        finally:
            await asyncio.to_thread(conn.close)

        return self._video_result(
            video_id, stored, was_regenerated=existing is not None and created, reused=not created
        )

    async def fetch_video_quiz(self, *, video_id: int) -> QuizGenerationResult | None:
        """Read a video's stored quiz without generating anything."""
        self._ensure_initialized()
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            stored = await asyncio.to_thread(module.fetch_video_quiz, conn, video_id)
        finally:
            await asyncio.to_thread(conn.close)
        if stored is None:
            return None
        return self._video_result(video_id, stored, was_regenerated=False, reused=True)

    def _video_result(
        self, video_id: int, stored: dict[str, Any], *, was_regenerated: bool, reused: bool
    ) -> QuizGenerationResult:
        questions = tuple(
            QuizQuestion(
                question=q["question"],
                options={letter: q[f"option_{letter.lower()}"] for letter in _OPTION_LETTERS},
                correct_option=q["answer"],
                explanation=q["explanation"],
                difficulty=q["difficulty"],
            )
            for q in stored["questions"]
        )
        return QuizGenerationResult(
            day=self._legacy_module.video_quiz_day(video_id),
            quiz_id=stored["quiz_id"],
            title=stored["title"],
            questions=questions,
            was_regenerated=was_regenerated,
            video_id=video_id,
            reused=reused,
        )

    def _fetch_existing_quiz(self, conn: Any, day: int) -> QuizGenerationResult | None:
        """Read a previously generated quiz back out of the database.

        Args:
            conn: An open ``psycopg2`` connection, as returned by the
                legacy module's ``connect_db``.
            day: The course day to fetch.

        Returns:
            The normalized quiz, or ``None`` if no quiz row is found
            (e.g. it was deleted concurrently).
        """
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT id, title FROM quizzes WHERE day = %s", (day,))
            quiz_row = cursor.fetchone()
            if quiz_row is None:
                return None
            quiz_id, title = quiz_row

            cursor.execute(
                """
                SELECT question, option_a, option_b, option_c, option_d,
                       answer, explanation, difficulty
                FROM quiz_questions
                WHERE quiz_id = %s
                ORDER BY id;
                """,
                (quiz_id,),
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()

        questions = tuple(
            QuizQuestion(
                question=row[0],
                options={
                    "A": row[1],
                    "B": row[2],
                    "C": row[3],
                    "D": row[4],
                },
                correct_option=row[5],
                explanation=row[6] or "",
                difficulty=row[7],
            )
            for row in rows
        )
        return QuizGenerationResult(
            day=day,
            quiz_id=quiz_id,
            title=title,
            questions=questions,
            was_regenerated=False,
        )

    def _normalize_question(self, raw_question: dict[str, Any]) -> QuizQuestion:
        """Convert a legacy raw question dict into a normalized :class:`QuizQuestion`.

        Args:
            raw_question: A single validated question dict as returned
                by ``generate_quiz_ai``.

        Returns:
            The normalized question.

        Raises:
            GatewayExecutionError: If ``raw_question`` is missing
                expected keys.
        """
        try:
            return QuizQuestion(
                question=str(raw_question["question"]),
                options={letter: str(raw_question[f"option_{letter.lower()}"]) for letter in _OPTION_LETTERS},
                correct_option=str(raw_question["answer"]),
                explanation=str(raw_question.get("explanation", "")),
                difficulty=str(raw_question.get("difficulty", "medium")),
            )
        except KeyError as exc:
            raise GatewayExecutionError(
                f"Legacy quiz engine returned an unexpected question shape: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

    async def health_check(self) -> GatewayHealth:
        """Report whether the FAISS metadata and Groq client are loaded.

        Returns:
            The gateway's current health status.
        """
        if not self._initialized:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
            detail=f"{len(self._metadata)} legacy day-based chunks loaded; per-video quizzes read transcripts directly.",
        )

    async def shutdown(self) -> None:
        """Release references to the loaded model, metadata, and client."""
        self._embed_model = None
        self._metadata = []
        self._groq_client = None
        self._legacy_module = None
        self._initialized = False
        logger.info("QuizGateway shut down.")
