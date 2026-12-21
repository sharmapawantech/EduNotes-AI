"""Per-video study material orchestration (quiz + flashcards).

``StudyMaterialService`` is the single place that generates a video's quiz
and flashcards and RECORDS what actually happened on the ``Video`` row
(``quiz_status``, ``flashcards_status``, ``study_materials_error``). Both the
processing pipeline and the owner's "regenerate" endpoint go through it, so
the owner always sees the truth:

* the two generators run independently — one failing never hides or blocks
  the other;
* a failure is logged with its real reason, stored on the video, and returned
  to the caller — it is never reported as a success;
* the video itself (transcript, chunks, index, summary, ``ready`` status) is
  never modified by a study-material failure;
* retrying with ``force=False`` (the default) reuses what already exists, so a
  retry cannot create duplicate quizzes or cards and costs no AI calls for
  material that is already there; ``force=True`` replaces only this video's
  material, atomically.

It never generates content itself — that stays in the legacy modules behind
the quiz/flashcard gateways.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Optional

from app.database.models.video import Video
from app.repositories import UnitOfWork, VideoRepository
from app.services.base import BaseService
from app.services.exceptions import ResourceNotFound, ValidationError
from app.services.types import ServiceResult

__all__ = [
    "StudyMaterialOutcome",
    "StudyMaterialsResult",
    "StudyMaterialService",
    "STUDY_READY",
    "STUDY_FAILED",
]

logger = logging.getLogger(__name__)

STUDY_READY = "ready"
STUDY_FAILED = "failed"
_MAX_ERROR_CHARS = 1000
_KINDS = ("quiz", "flashcards")


@dataclass(frozen=True, slots=True)
class StudyMaterialOutcome:
    """What happened for one kind of study material.

    Attributes:
        kind: ``"quiz"`` or ``"flashcards"``.
        status: ``"ready"`` or ``"failed"``.
        reused: ``True`` if existing material was kept (nothing regenerated).
        count: Number of questions / cards the video has afterwards.
        error: The actual failure reason when ``status == "failed"``.
    """

    kind: str
    status: str
    reused: bool = False
    count: int = 0
    error: Optional[str] = None


@dataclass(frozen=True, slots=True)
class StudyMaterialsResult:
    """Outcome of one generation run (only requested kinds are set)."""

    video_id: int
    quiz: Optional[StudyMaterialOutcome] = None
    flashcards: Optional[StudyMaterialOutcome] = None

    @property
    def outcomes(self) -> tuple[StudyMaterialOutcome, ...]:
        return tuple(o for o in (self.quiz, self.flashcards) if o is not None)

    @property
    def all_ready(self) -> bool:
        return all(o.status == STUDY_READY for o in self.outcomes)


def _truncate(message: str) -> str:
    message = " ".join(str(message).split())
    return message if len(message) <= _MAX_ERROR_CHARS else message[: _MAX_ERROR_CHARS - 1] + "…"


def _root_reason(exc: BaseException) -> str:
    """The most specific project-level message in an exception chain, without ``[layer]`` prefixes.

    Service/gateway wrappers re-wrap the real cause several times
    (``[quiz] Quiz generation failed: [quiz] ... : 429 rate limited``); the
    owner should see the innermost reason once.
    """
    root, cursor = exc, exc
    while cursor.__cause__ is not None:
        cursor = cursor.__cause__
        if type(cursor).__module__.startswith("app."):  # our own layers carry the readable message
            root = cursor
    return _truncate(re.sub(r"^\[[^\]]+\]\s*", "", str(root)) or exc.__class__.__name__)


def _merge_errors(existing: Optional[str], updates: dict[str, Optional[str]]) -> Optional[str]:
    """Rebuild the ``study_materials_error`` text (one ``kind: reason`` line per kind).

    Kinds that were not part of this run keep their previously stored line.
    """
    lines: dict[str, str] = {}
    for line in (existing or "").splitlines():
        kind, sep, reason = line.partition(": ")
        if sep and kind in _KINDS:
            lines[kind] = reason
    for kind, reason in updates.items():
        if reason:
            lines[kind] = reason
        else:
            lines.pop(kind, None)
    merged = "\n".join(f"{k}: {lines[k]}" for k in _KINDS if k in lines)
    return merged or None


class StudyMaterialService(BaseService):
    """Generates and tracks a video's quiz and flashcards."""

    def __init__(
        self,
        *,
        session_factory: Any,
        quiz_service: Any,
        flashcard_service: Any,
        settings: Optional[object] = None,
    ) -> None:
        super().__init__(
            name="study_material",
            description="Generates per-video quizzes and flashcards and records their status.",
            dependencies=("session_factory", "quiz_service", "flashcard_service"),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")
        self._quiz_service = self._require_dependency(quiz_service, "quiz_service")
        self._flashcard_service = self._require_dependency(flashcard_service, "flashcard_service")

    async def _ensure_video(self, video_id: int) -> None:
        async with UnitOfWork(self._session_factory) as uow:
            video = await uow.repository(VideoRepository, Video).get(video_id)
        if video is None:
            raise ResourceNotFound(f"No video found with id={video_id}", service_name=self.name)

    async def _run_quiz(self, video_id: int, force: bool) -> StudyMaterialOutcome:
        try:
            result = (await self._quiz_service.generate(video_id=video_id, force=force)).data
        except Exception as exc:  # noqa: BLE001 - recorded, never swallowed silently
            logger.error("Quiz generation failed for video_id=%s: %s", video_id, exc, exc_info=True)
            return StudyMaterialOutcome("quiz", STUDY_FAILED, error=_root_reason(exc))
        return StudyMaterialOutcome(
            "quiz", STUDY_READY, reused=bool(result.reused), count=len(result.questions)
        )

    async def _run_flashcards(self, video_id: int, force: bool) -> StudyMaterialOutcome:
        try:
            result = (await self._flashcard_service.generate(video_id=video_id, force=force)).data
        except Exception as exc:  # noqa: BLE001 - recorded, never swallowed silently
            logger.error("Flashcard generation failed for video_id=%s: %s", video_id, exc, exc_info=True)
            return StudyMaterialOutcome("flashcards", STUDY_FAILED, error=_root_reason(exc))
        return StudyMaterialOutcome(
            "flashcards", STUDY_READY, reused=bool(result.reused), count=len(result.cards)
        )

    async def _record(self, video_id: int, outcomes: tuple[StudyMaterialOutcome, ...]) -> None:
        """Persist the outcomes on the video row (best effort, never raises)."""
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                video = await repo.get(video_id)
                if video is None:  # deleted while generating
                    return
                values: dict[str, Any] = {}
                for outcome in outcomes:
                    values[f"{outcome.kind}_status"] = outcome.status
                values["study_materials_error"] = _merge_errors(
                    getattr(video, "study_materials_error", None),
                    {o.kind: (o.error if o.status == STUDY_FAILED else None) for o in outcomes},
                )
                await repo.update(video_id, **values)
                await uow.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Could not record study-material status for video_id=%s", video_id)

    async def generate(
        self,
        *,
        video_id: int,
        force: bool = False,
        quiz: bool = True,
        flashcards: bool = True,
    ) -> ServiceResult[StudyMaterialsResult]:
        """Generate the requested study materials for one video.

        Args:
            video_id: The EduNotes video.
            force: Replace existing material instead of reusing it.
            quiz: Generate the quiz.
            flashcards: Generate the flashcards.

        Returns:
            A result holding one outcome per requested kind. AI/generation
            failures do NOT raise: they are returned (and stored on the
            video) as ``failed`` outcomes.

        Raises:
            ValidationError: Nothing requested.
            ResourceNotFound: The video does not exist.
        """
        started_at = self._start_operation("generate")
        if not quiz and not flashcards:
            raise ValidationError("Select at least one of quiz or flashcards.", service_name=self.name)
        await self._ensure_video(video_id)

        quiz_outcome = await self._run_quiz(video_id, force) if quiz else None
        cards_outcome = await self._run_flashcards(video_id, force) if flashcards else None
        result = StudyMaterialsResult(video_id=video_id, quiz=quiz_outcome, flashcards=cards_outcome)
        await self._record(video_id, result.outcomes)

        self._complete_operation("generate", started_at)
        return ServiceResult.ok(result, started_at=started_at)
