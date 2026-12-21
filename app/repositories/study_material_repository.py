"""Read/write access to the per-video quiz and flashcard rows.

The quiz and flashcard tables belong to the legacy modules and are
intentionally not part of the ORM metadata (see migration
``0002_legacy_tables``), so this repository uses plain SQL — but EVERY query
here is scoped by the EduNotes ``video_id`` column. There is no ``day``
fallback and no ``chunk_source LIKE`` matching: a video can only ever see its
own quiz and its own flashcards.

Nothing here exposes the quiz answer key to callers that only need to render
questions: :meth:`list_quiz_questions` never selects ``answer`` or
``explanation``; the key is read separately by :meth:`get_answer_key` for
server-side grading only.
"""

from __future__ import annotations

import json
from typing import Any, Mapping, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = ["StudyMaterialRepository"]


class StudyMaterialRepository:
    """Video-scoped persistence for quizzes, quiz attempts and flashcards."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------ quiz
    async def get_video_quiz(self, video_id: int) -> Optional[Mapping[str, Any]]:
        """The quiz linked to ``video_id`` (``id``, ``title``), or ``None``."""
        row = (
            await self.session.execute(
                text("SELECT id, title FROM quizzes WHERE video_id = :vid"), {"vid": video_id}
            )
        ).mappings().first()
        return row

    async def list_quiz_questions(self, quiz_id: int) -> list[Mapping[str, Any]]:
        """Questions and options only — never the answer or explanation."""
        rows = (
            await self.session.execute(
                text(
                    """
                    SELECT id, question, option_a, option_b, option_c, option_d, difficulty
                    FROM quiz_questions WHERE quiz_id = :qid ORDER BY id ASC
                    """
                ),
                {"qid": quiz_id},
            )
        ).mappings().all()
        return list(rows)

    async def get_answer_key(self, quiz_id: int) -> dict[int, tuple[str, str]]:
        """``{question_id: (correct_letter, explanation)}`` in question order."""
        rows = (
            await self.session.execute(
                text("SELECT id, answer, explanation FROM quiz_questions WHERE quiz_id = :qid ORDER BY id ASC"),
                {"qid": quiz_id},
            )
        ).mappings().all()
        return {int(r["id"]): (str(r["answer"]).upper(), r["explanation"] or "") for r in rows}

    async def record_attempt(
        self,
        *,
        quiz_id: int,
        session_hash: str,
        score: int,
        total: int,
        passed: bool,
        answers: list[dict[str, Any]],
    ) -> None:
        """Store one anonymous attempt, keyed by the verified visitor-session hash."""
        await self.session.execute(
            text(
                """
                INSERT INTO quiz_attempts
                    (quiz_id, student_name, roll_number, score, total, passed, answers, session_hash)
                VALUES (:qid, 'Visitor', :roll, :score, :total, :passed, CAST(:answers AS JSONB), :shash)
                """
            ),
            {
                "qid": quiz_id,
                "roll": session_hash[:16],
                "score": score,
                "total": total,
                "passed": passed,
                "answers": json.dumps(answers),
                "shash": session_hash,
            },
        )

    # ------------------------------------------------------------ flashcards
    async def list_video_flashcards(self, video_id: int, limit: int = 500) -> list[Mapping[str, Any]]:
        """Flashcards whose ``video_id`` equals ``video_id`` — nothing else."""
        rows = (
            await self.session.execute(
                text(
                    """
                    SELECT id, front, back, type, difficulty, chunk_source
                    FROM flashcards WHERE video_id = :vid ORDER BY id ASC LIMIT :lim
                    """
                ),
                {"vid": video_id, "lim": limit},
            )
        ).mappings().all()
        return list(rows)

    # --------------------------------------------------------------- cleanup
    async def delete_video_quiz(self, video_id: int) -> None:
        """Delete the quiz linked to a video (questions/attempts cascade).

        ``quizzes.video_id`` is ``ON DELETE SET NULL``, so without this a
        deleted video would leave an orphaned quiz behind. Flashcards need no
        explicit cleanup: ``flashcards.video_id`` is ``ON DELETE CASCADE``.
        Runs inside a savepoint so a database without the legacy tables does
        not abort the caller's transaction.
        """
        try:
            async with self.session.begin_nested():
                await self.session.execute(
                    text("DELETE FROM quizzes WHERE video_id = :vid"), {"vid": video_id}
                )
        except Exception:  # noqa: BLE001 - legacy tables may not exist yet
            return
