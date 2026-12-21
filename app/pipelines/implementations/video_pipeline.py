"""VideoPipeline — orchestrates the end-to-end video processing lifecycle.

This pipeline coordinates the full processing chain for a single uploaded
video: download → transcribe → chunk → embed → index → quiz + flashcards.

It wraps the Service Layer (TranscriptService, EmbeddingService,
QuizService, FlashcardService, StudyMaterialService, VideoService, ArtifactService) and uses
the Storage Layer (BaseStorage) for raw video retrieval. All business
logic lives in the services; this pipeline only sequences calls and
tracks progress through the state machine.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, cast

from app.config import get_settings
from app.database.models.chunk import Chunk
from app.database.models.transcript import Transcript
from app.database.models.video import Video
from app.gateways.retrieval import RetrievalGateway
from app.gateways.types import TranscriptSegment
from app.pipelines.base import BasePipeline
from app.pipelines.context import VideoPipelineContext
from app.pipelines.exceptions import (
    PipelineExecutionError,
    PipelineValidationError,
)
from app.pipelines.execution import ExecutionEngine
from app.pipelines.registry import register_pipeline
from app.pipelines.states import PipelineState
from app.pipelines.types import (
    Checkpoint,
    PipelineHealth,
    PipelineHealthStatus,
    PipelineResult,
    PipelineStageResult,
    PipelineType,
    RetryPolicy,
)
from app.database.session import SessionFactory
from app.repositories import ChunkRepository, TranscriptRepository, UnitOfWork, VideoRepository
from app.services import (
    ArtifactService,
    EmbeddingService,
    FlashcardService,
    QuizService,
    StudyMaterialService,
    TranscriptService,
    VideoService,
)
from app.storage import BaseStorage, StorageManager

logger = logging.getLogger(__name__)


def _merge_segments(segments: list[dict], chunk_size: int) -> list[dict]:
    """Merge individual transcript segments into larger chunks.

    Reused from legacy_ai/embeddings.py logic for consistency.
    """
    if not segments:
        return []

    merged = []
    for i in range(0, len(segments), chunk_size):
        group = segments[i : i + chunk_size]

        valid = [s for s in group if str(s.get("text", "")).strip()]
        if not valid:
            continue

        merged_text = " ".join(str(s["text"]).strip() for s in valid)
        merged_start = valid[0].get("start", 0)
        merged_end = valid[-1].get("end", 0)

        merged.append({
            "start": merged_start,
            "end": merged_end,
            "text": merged_text,
        })

    return merged


class VideoPipeline(BasePipeline):
    """Concrete pipeline implementation for video processing.

    State machine:
        UPLOADED → TRANSCRIBING → CHUNKING → EMBEDDING → INDEXING
            → READY_FOR_QUERY → GENERATING_QUIZ → GENERATING_FLASHCARDS → COMPLETED
    """

    def __init__(
        self,
        *,
        context: VideoPipelineContext,
        retry_policy: RetryPolicy,
    ) -> None:
        super().__init__(context=context, retry_policy=retry_policy)

        # Service references (resolved in initialize)
        self._video_service: Optional[VideoService] = None
        self._transcript_service: Optional[TranscriptService] = None
        self._embedding_service: Optional[EmbeddingService] = None
        self._quiz_service: Optional[QuizService] = None
        self._flashcard_service: Optional[FlashcardService] = None
        self._study_service: Optional[StudyMaterialService] = None
        self._artifact_service: Optional[ArtifactService] = None
        self._storage: Optional[BaseStorage] = None
        self._session_factory: Optional[SessionFactory] = None

        # Runtime state
        self._local_video_path: Optional[Path] = None
        self._engine: Optional[ExecutionEngine] = None
        self._execution_task: Optional[asyncio.Task[Any]] = None
        self._video_id_int: Optional[int] = None
        self._transcript_segments: list[TranscriptSegment] = []

    @property
    def _context(self) -> VideoPipelineContext:
        """Type-narrowed context accessor."""
        return self.context  # type: ignore[return-value]

    def _require_session_factory(self) -> SessionFactory:
        if self._session_factory is None:
            raise PipelineExecutionError("VideoPipeline session factory is not initialized", pipeline_id=self._context.pipeline_id)
        return self._session_factory

    def _require_video_id(self) -> int:
        if self._video_id_int is None:
            raise PipelineExecutionError("VideoPipeline video ID has not been validated", pipeline_id=self._context.pipeline_id)
        return self._video_id_int

    def _require_engine(self) -> ExecutionEngine:
        if self._engine is None:
            raise PipelineExecutionError("VideoPipeline execution engine is not initialized", pipeline_id=self._context.pipeline_id)
        return self._engine

    def _require_video_service(self) -> VideoService:
        if self._video_service is None:
            raise PipelineExecutionError("VideoService is not initialized", pipeline_id=self._context.pipeline_id)
        return self._video_service

    def _require_transcript_service(self) -> TranscriptService:
        if self._transcript_service is None:
            raise PipelineExecutionError("TranscriptService is not initialized", pipeline_id=self._context.pipeline_id)
        return self._transcript_service

    def _require_embedding_service(self) -> EmbeddingService:
        if self._embedding_service is None:
            raise PipelineExecutionError("EmbeddingService is not initialized", pipeline_id=self._context.pipeline_id)
        return self._embedding_service

    def _require_study_service(self) -> StudyMaterialService:
        if self._study_service is None:
            raise PipelineExecutionError("StudyMaterialService is not initialized", pipeline_id=self._context.pipeline_id)
        return self._study_service

    def _require_artifact_service(self) -> ArtifactService:
        if self._artifact_service is None:
            raise PipelineExecutionError("ArtifactService is not initialized", pipeline_id=self._context.pipeline_id)
        return self._artifact_service

    def _require_storage(self) -> BaseStorage:
        if self._storage is None:
            raise PipelineExecutionError("Storage is not initialized", pipeline_id=self._context.pipeline_id)
        return self._storage

    async def initialize(self) -> None:
        """Resolve all service dependencies from the Service Manager."""
        from app.services import get_service_manager

        service_manager = await get_service_manager()

        self._video_service = cast(VideoService, await service_manager.get_service("video"))
        self._transcript_service = cast(TranscriptService, await service_manager.get_service("transcript"))
        self._embedding_service = cast(EmbeddingService, await service_manager.get_service("embedding"))
        self._quiz_service = cast(QuizService, await service_manager.get_service("quiz"))
        self._flashcard_service = cast(FlashcardService, await service_manager.get_service("flashcard"))
        self._study_service = cast(StudyMaterialService, await service_manager.get_service("study_material"))
        self._artifact_service = cast(ArtifactService, await service_manager.get_service("artifact"))
        self._storage = await StorageManager.get_storage()
        self._session_factory = self._require_video_service()._session_factory

        self._engine = ExecutionEngine(
            pipeline_id=self._context.pipeline_id,
            retry_policy=self.retry_policy,
        )

        self._initialized = True
        logger.info("VideoPipeline initialized for video_id=%s", self._context.video_id)

    async def validate(self) -> None:
        """Validate that required context fields are present and video exists."""
        if not self._context.video_id:
            raise PipelineValidationError(
                "VideoPipelineContext.video_id is required.",
                pipeline_id=self._context.pipeline_id,
            )
        if not self._context.source_object_key:
            raise PipelineValidationError(
                "VideoPipelineContext.source_object_key is required.",
                pipeline_id=self._context.pipeline_id,
            )

        # Verify video exists in DB
        try:
            self._video_id_int = int(self._context.video_id)
        except ValueError as exc:
            raise PipelineValidationError(
                f"Invalid video_id: {self._context.video_id}",
                pipeline_id=self._context.pipeline_id,
            ) from exc

        async with UnitOfWork(self._require_session_factory()) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await repo.get(self._require_video_id())
            if video is None:
                raise PipelineValidationError(
                    f"Video not found: {self._video_id_int}",
                    pipeline_id=self._context.pipeline_id,
                )

    async def execute(self) -> PipelineResult:
        """Run the pipeline from current state through to completion."""
        if not self._initialized:
            raise PipelineExecutionError("Pipeline not initialized", pipeline_id=self._context.pipeline_id)

        self._execution_task = asyncio.current_task()
        engine = self._require_engine()
        started_at = engine.stage_results[0].started_at if engine.stage_results else None
        # We'll build the final result from engine's recorded stage results

        # Ensure we start from the correct state
        if self.current_state == PipelineState.UPLOADED:
            self._state_machine.transition(PipelineState.TRANSCRIBING)

        try:
            # Linear stages (each stage transitions cleanly once)
            for state in (
                PipelineState.TRANSCRIBING,
                PipelineState.CHUNKING,
                PipelineState.EMBEDDING,
                PipelineState.INDEXING,
            ):
                if self._state_machine.current_state != state:
                    continue
                await self._run_stage(state)

            # Optional non-fatal summary/chapters generation (failure must NOT fail the video)
            await self._run_optional_summary()

            # Optional non-fatal study material generation. A failure here must
            # never fail or corrupt the video, but it must not be invisible
            # either: StudyMaterialService stores the real outcome (status +
            # reason) on the video row, and we log the reason here too.
            if self._state_machine.current_state == PipelineState.READY_FOR_QUERY:
                self._state_machine.transition(PipelineState.GENERATING_QUIZ)
            for label, stage in (
                ("quiz", self._run_generating_quiz),
                ("flashcards", self._run_generating_flashcards),
            ):
                try:
                    await stage()
                except Exception as exc:  # noqa: BLE001
                    logger.error(
                        "Study-material generation (%s) FAILED for video_id=%s: %s. The video stays "
                        "'ready'; the owner can retry with POST /videos/%s/study-materials.",
                        label, self._video_id_int, exc, self._require_video_id(),
                    )
                # Quiz and flashcards are sequential. Advance after the quiz
                # attempt whether it succeeded or failed, so flashcards can run
                # independently and the final COMPLETED transition is valid.
                if (
                    label == "quiz"
                    and self._state_machine.current_state is PipelineState.GENERATING_QUIZ
                ):
                    self._state_machine.transition(PipelineState.GENERATING_FLASHCARDS)

            # Transition cleanly to COMPLETED
            if not self._state_machine.is_terminal:
                self._state_machine.transition(PipelineState.COMPLETED)

            # Mark video ready (owner explicitly publishes when ready)
            await self._update_video_status("ready", PipelineState.COMPLETED)
            return self._build_result(started_at)
        except asyncio.CancelledError:
            if self._state_machine.current_state is PipelineState.COMPLETED:
                # The pipeline reached its terminal success state; cancellation
                # during the final DB write must not downgrade a completed video.
                if self._video_id_int is not None and self._session_factory is not None:
                    try:
                        await self._update_video_status("ready", PipelineState.COMPLETED)
                    except Exception:  # noqa: BLE001
                        logger.exception(
                            "Could not persist completed status for video_id=%s.",
                            self._require_video_id(),
                        )
            else:
                if not self._state_machine.is_terminal:
                    self._state_machine.transition(PipelineState.CANCELLED)
                if self._video_id_int is not None and self._session_factory is not None:
                    try:
                        await self._update_video_status("cancelled", PipelineState.CANCELLED)
                    except Exception:  # noqa: BLE001
                        logger.exception(
                            "Could not persist cancellation for video_id=%s.",
                            self._require_video_id(),
                        )
            raise
        except Exception as exc:  # noqa: BLE001
            if not self._state_machine.is_terminal:
                self._state_machine.transition(PipelineState.FAILED)
            async with UnitOfWork(self._require_session_factory()) as uow:
                repo = uow.repository(VideoRepository, Video)
                await repo.mark_failed(self._require_video_id(), str(exc))
                await repo.update(self._require_video_id(), pipeline_stage=PipelineState.FAILED.value)
                await uow.commit()
            raise
        finally:
            await self._cleanup_temp()
            self._execution_task = None

    async def _run_stage(self, state: PipelineState) -> PipelineStageResult:
        """Execute a single pipeline stage with retry logic."""
        stage_fn = self._get_stage_fn(state)
        result = await self._require_engine().run_stage(state, stage_fn)
        self._state_machine.transition(self._next_state(state))
        return result

    def _get_stage_fn(self, state: PipelineState) -> Callable[[], Awaitable[None]]:
        """Map pipeline state to its implementation method."""
        return {
            PipelineState.TRANSCRIBING: self._run_transcribing,
            PipelineState.CHUNKING: self._run_chunking,
            PipelineState.EMBEDDING: self._run_embedding,
            PipelineState.INDEXING: self._run_indexing,
            PipelineState.GENERATING_QUIZ: self._run_generating_quiz,
            PipelineState.GENERATING_FLASHCARDS: self._run_generating_flashcards,
        }[state]

    def _next_state(self, current: PipelineState) -> PipelineState:
        """Get the next state after successful completion of current."""
        return {
            PipelineState.TRANSCRIBING: PipelineState.CHUNKING,
            PipelineState.CHUNKING: PipelineState.EMBEDDING,
            PipelineState.EMBEDDING: PipelineState.INDEXING,
            PipelineState.INDEXING: PipelineState.READY_FOR_QUERY,
            PipelineState.READY_FOR_QUERY: PipelineState.GENERATING_QUIZ,
            PipelineState.GENERATING_QUIZ: PipelineState.GENERATING_FLASHCARDS,
            PipelineState.GENERATING_FLASHCARDS: PipelineState.COMPLETED,
        }[current]

    async def _run_transcribing(self) -> None:
        """Download video and generate transcript via TranscriptService."""
        await self._update_video_status("processing", PipelineState.TRANSCRIBING)

        # Check reusable transcript outputs before downloading the potentially
        # large source video again during a retry.
        settings = get_settings()
        language = getattr(settings.pipeline, "whisper_language", None) or None
        task = getattr(settings.pipeline, "whisper_task", "transcribe")
        model_size = getattr(settings.pipeline, "whisper_model_size", "base")

        chunks_dir = Path(__file__).resolve().parents[3] / "legacy_ai" / "chunks"
        chunks_dir.mkdir(parents=True, exist_ok=True)
        chunk_json_path = chunks_dir / f"video_{self._video_id_int}.json"

        async with UnitOfWork(self._require_session_factory()) as uow:
            t_repo = uow.repository(TranscriptRepository, Transcript)
            existing_t = await t_repo.get(self._require_video_id())
        if existing_t is not None and chunk_json_path.exists():
            logger.info("Reusing existing transcript for video_id=%d", self._video_id_int)
            self._transcript_segments = []
            return

        # Download only when transcript regeneration is actually required.
        temp_path = await self._download_video()

        result = await self._require_transcript_service().regenerate(
            video_id=self._require_video_id(),
            file_path=temp_path,
            language=language,
            task=task,
            model_size=model_size,
            output_path=chunk_json_path,
        )

        if not result.success:
            raise PipelineExecutionError(
                f"Transcript generation failed: {result.error}",
                pipeline_id=self._context.pipeline_id,
            )

        transcript_row = result.data
        if transcript_row and transcript_row.output_path:
            await self._store_transcript_artifact(transcript_row)

        # Ensure legacy_ai/chunks/video_{id}.json carries video_id, title, and real segments
        import json
        async with UnitOfWork(self._require_session_factory()) as uow:
            v_repo = uow.repository(VideoRepository, Video)
            video_row = await v_repo.get(self._require_video_id())
        source_json = Path(transcript_row.output_path) if (transcript_row and transcript_row.output_path) else chunk_json_path
        segments_list: list[dict[str, Any]] = []
        if source_json.exists():
            try:
                raw = json.loads(source_json.read_text(encoding="utf-8"))
                segments_list = raw.get("segments", [])
            except Exception:  # noqa: BLE001
                segments_list = []
        if transcript_row:
            payload = {
                "filename": video_row.filename if video_row else f"video_{self._video_id_int}.mp4",
                "video_id": self._require_video_id(),
                "title": video_row.title if video_row else f"Video {self._video_id_int}",
                "language": transcript_row.language,
                "full_text": transcript_row.full_text,
                "segments": segments_list,
            }
            chunk_json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        self._transcript_segments = []

    async def _run_chunking(self) -> None:
        """Fetch transcript, split into chunks using actual Whisper segments, persist to DB."""
        await self._update_video_status("processing", PipelineState.CHUNKING)

        async with UnitOfWork(self._require_session_factory()) as uow:
            transcript_repo = uow.repository(TranscriptRepository, Transcript)
            transcript = await transcript_repo.get(self._require_video_id())
            if transcript is None:
                raise PipelineExecutionError(
                    f"No transcript found for video_id={self._video_id_int}",
                    pipeline_id=self._context.pipeline_id,
                )

            # Use actual Whisper segments from transcription stage
            # These have accurate start/end timestamps from the audio
            if self._transcript_segments:
                # Convert TranscriptSegment to dict format for _merge_segments
                segments = [
                    {"start": seg.start_seconds, "end": seg.end_seconds, "text": seg.text}
                    for seg in self._transcript_segments
                ]
                logger.info("Using %d actual Whisper segments for video_id=%d", len(segments), self._video_id_int)
            else:
                # Fallback: try to load segments from JSON artifact if available
                segments = await self._load_segments_from_artifact(transcript)
                if not segments:
                    logger.warning("No Whisper segments available for video_id=%d, using fallback reconstruction", self._video_id_int)
                    segments = self._reconstruct_segments_fallback(transcript.full_text)

            # Merge segments into chunks (4 sentences per chunk, matching legacy)
            merged_chunks = _merge_segments(segments, chunk_size=4)

            # Persist chunks to DB with accurate timestamps (clear old chunks on retry)
            chunk_repo = uow.repository(ChunkRepository, Chunk)
            await chunk_repo.delete_by_video(self._require_video_id())
            chunk_entities = [
                Chunk(
                    video_id=self._require_video_id(),
                    chunk_index=idx,
                    text=chunk["text"],
                    start_seconds=chunk["start"],
                    end_seconds=chunk["end"],
                )
                for idx, chunk in enumerate(merged_chunks)
            ]
            await chunk_repo.save_chunks(chunk_entities)

            # Ensure chunk JSON file carries the video_id and segments for FAISS indexing
            import json
            chunks_dir = Path(__file__).resolve().parents[3] / "legacy_ai" / "chunks"
            chunks_dir.mkdir(parents=True, exist_ok=True)
            chunk_json_path = chunks_dir / f"video_{self._video_id_int}.json"
            video_repo = uow.repository(VideoRepository, Video)
            video = await video_repo.get(self._require_video_id())
            duration = max((float(c["end"]) for c in merged_chunks), default=0.0)
            if video and duration > 0:
                await video_repo.update(self._require_video_id(), duration_seconds=duration)
            chunk_json_path.write_text(
                json.dumps(
                    {
                        "video_id": self._require_video_id(),
                        "filename": video.filename if video else f"video_{self._video_id_int}.mp4",
                        "title": video.title if video else f"Video {self._video_id_int}",
                        "full_text": transcript.full_text,
                        "segments": segments,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            await uow.commit()

            logger.info("Persisted %d chunks with accurate timestamps for video_id=%d", len(chunk_entities), self._video_id_int)

    async def _load_segments_from_artifact(self, transcript: Transcript) -> list[dict]:
        """Try to load Whisper segments from the JSON artifact file."""
        if not transcript.output_path:
            return []
        try:
            import json
            from pathlib import Path
            artifact_path = Path(transcript.output_path)
            if not artifact_path.exists():
                return []
            data = json.loads(artifact_path.read_text(encoding="utf-8"))
            return data.get("segments", [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to load segments from artifact: %s", exc)
            return []

    def _reconstruct_segments_fallback(self, full_text: str) -> list[dict]:
        """Fallback: reconstruct simple segments from full text (no accurate timestamps).

        This is only used when Whisper segments are unavailable.
        Timestamps will be approximate.
        """
        import re
        sentences = re.split(r'(?<=[.!?])\s+', full_text.strip())
        segments = []
        current_time = 0.0
        for sent in sentences:
            if sent.strip():
                # Rough estimate: ~150 words per minute = 2.5 words per second
                word_count = len(sent.split())
                duration = max(1.0, word_count / 2.5)
                segments.append({
                    "start": current_time,
                    "end": current_time + duration,
                    "text": sent.strip(),
                })
                current_time = segments[-1]["end"]
        return segments

    async def _run_embedding(self) -> None:
        """Build corpus-wide FAISS index via EmbeddingService."""
        await self._update_video_status("processing", PipelineState.EMBEDDING)

        settings = get_settings()
        result = await self._require_embedding_service().generate(chunk_size=settings.embedding.chunk_size_sentences)
        if not result.success:
            raise PipelineExecutionError(
                f"Embedding index build failed: {result.error}",
                pipeline_id=self._context.pipeline_id,
            )

    async def _run_indexing(self) -> None:
        """Refresh loaded RetrievalGateway index and mark video ready."""
        await self._update_video_status("processing", PipelineState.INDEXING)
        try:
            from app.gateways import GatewayType, get_gateway_manager

            gm = await get_gateway_manager()
            retrieval_gw = cast(RetrievalGateway, await gm.get_gateway(GatewayType.RETRIEVAL))
            await retrieval_gw.reload_index()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not reload RetrievalGateway index in-place: %s", exc)
        await self._update_video_status("ready", PipelineState.READY_FOR_QUERY)

    async def _run_optional_summary(self) -> None:
        """Optional summary and chapter generation (non-fatal)."""
        try:
            await self._require_video_service().generate_summary(video_id=self._require_video_id())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Optional summary generation failed for video_id=%s: %s", self._video_id_int, exc)

    async def _run_generating_quiz(self) -> None:
        """Generate this video's quiz (keeps the video ``ready``).

        Uses ``force=False``: a retry reuses an existing quiz instead of
        creating a duplicate or paying for another AI call.
        """
        await self._update_video_status("ready", PipelineState.GENERATING_QUIZ)
        await self._generate_study_materials(quiz=True, flashcards=False)

    async def _run_generating_flashcards(self) -> None:
        """Generate this video's flashcards (keeps the video ``ready``)."""
        await self._update_video_status("ready", PipelineState.GENERATING_FLASHCARDS)
        await self._generate_study_materials(quiz=False, flashcards=True)

    async def _generate_study_materials(self, *, quiz: bool, flashcards: bool) -> None:
        """Run one kind of study-material generation and fail loudly if it failed.

        ``StudyMaterialService`` already recorded the outcome on the video;
        raising here only makes the stage visibly fail instead of being
        reported as a success.
        """
        result = await self._require_study_service().generate(
            video_id=self._require_video_id(), force=False, quiz=quiz, flashcards=flashcards
        )
        if result.data is None:
            raise PipelineExecutionError(
                "Study-material generation returned no outcome data.",
                pipeline_id=self._context.pipeline_id,
            )
        failed = [o for o in result.data.outcomes if o.status != "ready"]
        if failed:
            raise PipelineExecutionError(
                "; ".join(f"{o.kind} generation failed: {o.error}" for o in failed),
                pipeline_id=self._context.pipeline_id,
            )

    async def _download_video(self) -> Path:
        """Download video from storage to temp file."""
        temp_dir = Path(tempfile.gettempdir()) / "videopipeline" / self._context.pipeline_id
        temp_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(self._context.source_object_key).suffix.lower() or ".mp4"
        temp_path = temp_dir / f"video_{self._video_id_int}{suffix}"

        result = await self._require_storage().download(
            self._context.source_object_key,
            destination_path=str(temp_path),
        )

        self._local_video_path = temp_path
        logger.info("Downloaded video to %s", temp_path)
        return temp_path

    async def _store_transcript_artifact(self, transcript: Transcript) -> None:
        """Store transcript JSON as an artifact for persistence."""
        if not transcript.output_path:
            return

        artifact_path = Path(transcript.output_path)
        if not artifact_path.exists():
            return

        data = artifact_path.read_bytes()
        await self._require_artifact_service().create(
            video_id=self._require_video_id(),
            artifact_type="transcript_export",
            data=data,
            content_type="application/json",
        )

    async def _update_video_status(
        self,
        status: str,
        pipeline_stage: PipelineState,
    ) -> None:
        """Update video status and pipeline_stage in DB."""
        async with UnitOfWork(self._require_session_factory()) as uow:
            repo = uow.repository(VideoRepository, Video)
            await repo.update(
                self._require_video_id(),
                status=status,
                pipeline_stage=pipeline_stage.value,
            )
            await uow.commit()

    def _build_result(self, started_at: Optional[Any] = None) -> PipelineResult:
        """Build final PipelineResult from engine's recorded data."""
        from datetime import datetime, timezone

        completed_at = datetime.now(timezone.utc)
        success = self.current_state == PipelineState.COMPLETED

        return PipelineResult(
            pipeline_id=self._context.pipeline_id,
            pipeline_type=self._context.pipeline_type,
            final_state=self.current_state,
            success=success,
            stage_results=tuple(self._require_engine().stage_results) if self._engine else (),
            started_at=started_at or completed_at,
            completed_at=completed_at,
            error_message=None if success else f"Pipeline ended in state: {self.current_state.value}",
        )

    async def cancel_execution(self) -> None:
        """Cancel the active execution, await its cleanup, then release resources."""
        task = self._execution_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        if not self._state_machine.is_terminal:
            self._state_machine.transition(PipelineState.CANCELLED)
            if self._video_id_int is not None and self._session_factory is not None:
                await self._update_video_status("cancelled", PipelineState.CANCELLED)

        if self._initialized:
            await self.shutdown()

    async def resume(self, checkpoint: Checkpoint) -> PipelineResult:
        """Resume execution from a previously saved checkpoint."""
        # Restore state machine
        self._state_machine.restore(
            current_state=checkpoint.state,
            completed_states=checkpoint.completed_states,
        )

        # Re-initialize services if needed
        if not self._initialized:
            await self.initialize()

        # Continue execution from current state
        return await self.execute()

    async def rollback(self) -> None:
        """Best-effort rollback: delete temp file, mark video failed."""
        await self._cleanup_temp()
        await self._update_video_status("failed", PipelineState.FAILED)

    async def health_check(self) -> PipelineHealth:
        """Check whether all services and storage are healthy."""
        try:
            # Check storage
            storage_health = await self._require_storage().health_check()

            # Check services
            services = [
                ("video", self._video_service),
                ("transcript", self._transcript_service),
                ("embedding", self._embedding_service),
                ("quiz", self._quiz_service),
                ("flashcard", self._flashcard_service),
                ("study_material", self._study_service),
                ("artifact", self._artifact_service),
            ]

            for name, service in services:
                if service is None:
                    return PipelineHealth(
                        status=PipelineHealthStatus.UNHEALTHY,
                        pipeline_type=self._context.pipeline_type,
                        detail=f"Service '{name}' not initialized",
                    )

            if not storage_health.healthy:
                return PipelineHealth(
                    status=PipelineHealthStatus.DEGRADED,
                    pipeline_type=self._context.pipeline_type,
                    detail=f"Storage unhealthy: {storage_health.details}",
                )

            return PipelineHealth(
                status=PipelineHealthStatus.HEALTHY,
                pipeline_type=self._context.pipeline_type,
            )
        except Exception as exc:  # noqa: BLE001
            return PipelineHealth(
                status=PipelineHealthStatus.UNHEALTHY,
                pipeline_type=self._context.pipeline_type,
                detail=str(exc),
            )

    async def shutdown(self) -> None:
        """Cleanup temp file and release service references."""
        await self._cleanup_temp()
        self._video_service = None
        self._transcript_service = None
        self._embedding_service = None
        self._quiz_service = None
        self._flashcard_service = None
        self._study_service = None
        self._artifact_service = None
        self._storage = None
        self._session_factory = None
        self._engine = None
        self._initialized = False
        logger.info("VideoPipeline shut down for video_id=%s", self._context.video_id)

    async def _cleanup_temp(self) -> None:
        """Delete temporary video file and its empty pipeline directory if they exist."""
        if self._local_video_path:
            parent = self._local_video_path.parent
            if self._local_video_path.exists():
                try:
                    self._local_video_path.unlink(missing_ok=True)
                    logger.info("Cleaned up temp file: %s", self._local_video_path)
                except OSError as exc:
                    logger.warning("Failed to clean up temp file %s: %s", self._local_video_path, exc)
            try:
                if parent.exists() and parent.parent.name == "videopipeline":
                    parent.rmdir()
            except OSError:
                pass


# Register the pipeline on module import
register_pipeline(
    PipelineType.VIDEO_PROCESSING,
    VideoPipeline,
)