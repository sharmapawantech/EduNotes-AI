"""Business orchestration for the transcript lifecycle.

``TranscriptService`` coordinates calling the Gateway Layer's
:class:`~app.gateways.transcription.TranscriptionGateway` (which wraps
the legacy Whisper-based ``translate.py`` module) and persisting the
resulting transcript as a
:class:`~app.database.models.transcript.Transcript` row via
:class:`~app.repositories.transcript_repository.TranscriptRepository`.
It never imports ``translate.py`` or calls Whisper directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from app.database.models.transcript import Transcript
from app.database.session import SessionFactory
from app.gateways import GatewayManager, GatewayType, TranscriptionGateway
from app.gateways import GatewayError as _GatewayError
from app.repositories import TranscriptRepository, UnitOfWork
from app.services.base import BaseService
from app.services.exceptions import DuplicateResource, ExecutionError, ResourceNotFound
from app.services.types import ExecutionState, OperationResult, ServiceResult

__all__ = ["TranscriptService"]


class TranscriptService(BaseService):
    """Orchestrates generating, storing, and retrieving video transcripts."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        gateway_manager: GatewayManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            session_factory: Shared database session factory, used to
                open a :class:`~app.repositories.unit_of_work.UnitOfWork`
                per operation.
            gateway_manager: Manager used to obtain the initialized
                :class:`~app.gateways.transcription.TranscriptionGateway`.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="transcript",
            description="Generates and persists video transcripts via the transcription gateway.",
            dependencies=("session_factory", "gateway_manager"),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _gateway(self) -> TranscriptionGateway:
        """Resolve the initialized transcription gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.transcription.TranscriptionGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.TRANSCRIPTION)
        return gateway  # type: ignore[return-value]

    async def _get_transcript_or_raise(self, repo: TranscriptRepository, video_id: int) -> Transcript:
        """Fetch a transcript by video id, raising if none exists.

        Args:
            repo: The transcript repository to query.
            video_id: Primary key of the owning video.

        Returns:
            The matching transcript.

        Raises:
            ResourceNotFound: If no transcript exists for ``video_id``.
        """
        transcript = await repo.get(video_id)
        if transcript is None:
            raise ResourceNotFound(
                f"No transcript found for video_id={video_id!r}.",
                service_name=self.name,
                resource_id=video_id,
            )
        return transcript

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def generate(
        self,
        *,
        video_id: int,
        file_path: Union[str, Path],
        language: Optional[str] = None,
        task: Optional[str] = None,
        model_size: Optional[str] = None,
        output_path: Optional[Union[str, Path]] = None,
    ) -> ServiceResult[Transcript]:
        """Transcribe a video's media file and persist the result.

        Args:
            video_id: Primary key of the owning video.
            file_path: Local filesystem path of the video's media
                file, as resolved by the caller (e.g.
                :class:`~app.services.pipeline_service.PipelineService`).
            language: Source language code, forwarded to the gateway.
            task: Whisper task (``"transcribe"`` or ``"translate"``),
                forwarded to the gateway.
            model_size: Whisper model size, forwarded to the gateway.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            persisted transcript.

        Raises:
            DuplicateResource: If a transcript already exists for
                ``video_id``. Use :meth:`regenerate` to replace it.
            ExecutionError: If the transcription gateway fails.
        """
        started_at = self._start_operation("generate")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(TranscriptRepository, Transcript)
            if await repo.exists(video_id=video_id):
                self._fail_operation("generate", started_at, ValueError("transcript already exists"))
                raise DuplicateResource(
                    f"A transcript already exists for video_id={video_id!r}. "
                    "Use regenerate() to replace it.",
                    service_name=self.name,
                )

            try:
                gateway = await self._gateway()
                result = await gateway.transcribe(
                    file_path=file_path,
                    language=language,
                    task=task,
                    model_size=model_size,
                    output_path=output_path,
                )
            except _GatewayError as exc:
                self._fail_operation("generate", started_at, exc)
                raise ExecutionError(f"Transcript generation failed: {exc}", service_name=self.name) from exc

            transcript = await repo.save(
                Transcript(
                    video_id=video_id,
                    language=result.language,
                    full_text=result.full_text,
                    output_path=result.output_path,
                )
            )
            await uow.commit()

        self._complete_operation("generate", started_at)
        return ServiceResult.ok(transcript, started_at=started_at)

    async def regenerate(
        self,
        *,
        video_id: int,
        file_path: Union[str, Path],
        language: Optional[str] = None,
        task: Optional[str] = None,
        model_size: Optional[str] = None,
        output_path: Optional[Union[str, Path]] = None,
    ) -> ServiceResult[Transcript]:
        """Transcribe first, then replace any existing transcript atomically."""
        started_at = self._start_operation("regenerate")
        try:
            gateway = await self._gateway()
            result = await gateway.transcribe(
                file_path=file_path,
                language=language,
                task=task,
                model_size=model_size,
                output_path=output_path,
            )
        except _GatewayError as exc:
            self._fail_operation("regenerate", started_at, exc)
            raise ExecutionError(f"Transcript generation failed: {exc}", service_name=self.name) from exc

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(TranscriptRepository, Transcript)
            existing = await repo.get(video_id)
            if existing is not None:
                await repo.delete(existing.id)
                await uow.session.flush()
            transcript = await repo.save(
                Transcript(
                    video_id=video_id,
                    language=result.language,
                    full_text=result.full_text,
                    output_path=result.output_path,
                )
            )
            await uow.commit()

        self._complete_operation("regenerate", started_at)
        return ServiceResult.ok(transcript, started_at=started_at)

    async def delete(self, *, video_id: int) -> OperationResult:
        """Delete the transcript on record for a video, if any.

        Args:
            video_id: Primary key of the owning video.

        Returns:
            The outcome of the deletion.
        """
        started_at = self._start_operation("delete")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(TranscriptRepository, Transcript)
            transcript = await repo.get(video_id)
            if transcript is None:
                duration_ms = self._complete_operation("delete", started_at)
                return OperationResult(
                    operation="delete",
                    success=True,
                    message=f"No transcript existed for video_id={video_id!r}.",
                    execution_state=ExecutionState.SUCCEEDED,
                    duration_ms=duration_ms,
                )
            await repo.delete(transcript.id)
            await uow.commit()

        duration_ms = self._complete_operation("delete", started_at)
        return OperationResult(
            operation="delete",
            success=True,
            message=f"Transcript for video_id={video_id!r} deleted.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )

    async def fetch(self, *, video_id: int) -> ServiceResult[Transcript]:
        """Fetch the transcript on record for a video.

        Args:
            video_id: Primary key of the owning video.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            transcript.

        Raises:
            ResourceNotFound: If no transcript exists for ``video_id``.
        """
        started_at = self._start_operation("fetch")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(TranscriptRepository, Transcript)
            transcript = await self._get_transcript_or_raise(repo, video_id)

        self._complete_operation("fetch", started_at)
        return ServiceResult.ok(transcript, started_at=started_at)

    async def exists(self, *, video_id: int) -> bool:
        """Check whether a transcript has already been generated for a video.

        Args:
            video_id: Primary key of the owning video.

        Returns:
            ``True`` if a transcript exists for ``video_id``.
        """
        started_at = self._start_operation("exists")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(TranscriptRepository, Transcript)
            found = await repo.exists(video_id=video_id)

        self._complete_operation("exists", started_at)
        return found
