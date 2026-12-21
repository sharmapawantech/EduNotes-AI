"""Singleton pipeline manager.

``PipelineManager`` is the single runtime object the rest of the
application asks to run, resume, retry, cancel, or check the status of
a pipeline execution. It mirrors ``app.providers.provider_manager`` and
``app.storage.manager`` in lifecycle style, with one structural
difference: where a provider or storage backend has exactly one active
instance per process, many pipeline executions run concurrently (one
per video), so this manager caches instances by ``pipeline_id`` rather
than caching a single instance.

It contains no AI logic, no storage access, and no database access —
it only constructs pipelines (via
:func:`app.pipelines.factory.create_pipeline`), calls their lifecycle
methods, and tracks which instance corresponds to which
``pipeline_id``.
"""

from __future__ import annotations

import asyncio
from typing import ClassVar, Optional

from app.pipelines.base import BasePipeline
from app.pipelines.context import PipelineContext
from app.pipelines.exceptions import (
    PipelineCancellationError,
    PipelineCheckpointError,
    PipelineValidationError,
)
from app.pipelines.execution import build_pipeline_progress
from app.pipelines.factory import create_pipeline
from app.pipelines.types import Checkpoint, PipelineResult, RetryPolicy


class PipelineManager:
    """Coordinates the lifecycle of one or more concurrent pipeline executions.

    Only one instance of this class exists per process, obtained via
    :meth:`get_instance` (or the module-level :func:`get_pipeline_manager`
    helper). Direct instantiation is not supported.
    """

    _instance: ClassVar[Optional["PipelineManager"]] = None
    _instance_lock: ClassVar[asyncio.Lock] = asyncio.Lock()

    def __init__(self) -> None:
        """Initialize empty internal state.

        Raises:
            RuntimeError: If called directly instead of through
                :meth:`get_instance`.
        """
        if PipelineManager._instance is not None:
            raise RuntimeError(
                "PipelineManager is a singleton; use "
                "PipelineManager.get_instance() instead of instantiating "
                "it directly."
            )
        self._pipelines: dict[str, BasePipeline] = {}
        self._lock = asyncio.Lock()

    @classmethod
    async def get_instance(cls) -> "PipelineManager":
        """Return the process-wide singleton instance, creating it if needed.

        Returns:
            The shared :class:`PipelineManager` instance.
        """
        if cls._instance is not None:
            return cls._instance

        async with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
        return cls._instance

    async def start_pipeline(
        self,
        context: PipelineContext,
        *,
        retry_policy: Optional[RetryPolicy] = None,
        replace_terminal: bool = False,
    ) -> PipelineResult:
        """Construct, initialize, validate, and run a new pipeline execution."""
        async with self._lock:
            existing = self._pipelines.get(context.pipeline_id)
            if existing is not None:
                if replace_terminal and existing.current_state.is_terminal:
                    if existing.is_initialized:
                        await existing.shutdown()
                    self._pipelines.pop(context.pipeline_id, None)
                else:
                    raise PipelineValidationError(
                        "A pipeline with this id is already tracked by the "
                        "manager. Use resume_pipeline() or retry_pipeline() "
                        "instead of starting a new one.",
                        pipeline_id=context.pipeline_id,
                    )
            pipeline = create_pipeline(context, retry_policy=retry_policy)
            self._pipelines[context.pipeline_id] = pipeline

        try:
            await pipeline.initialize()
            await pipeline.validate()
            return await pipeline.execute()
        except asyncio.CancelledError:
            if not pipeline._state_machine.is_terminal:  # noqa: SLF001
                from app.pipelines.states import PipelineState
                pipeline._state_machine.transition(PipelineState.CANCELLED)  # noqa: SLF001
            # Shutdown is safe after the awaited initialization/execution
            # has unwound; it also cleans partially initialized resources.
            await pipeline.shutdown()
            raise
        except Exception:
            if not pipeline._state_machine.is_terminal:  # noqa: SLF001
                from app.pipelines.states import PipelineState
                pipeline._state_machine.transition(PipelineState.FAILED)  # noqa: SLF001
            await pipeline.shutdown()
            raise

    async def resume_pipeline(self, checkpoint: Checkpoint) -> PipelineResult:
        """Resume a tracked pipeline execution from a saved checkpoint.

        Args:
            checkpoint: The checkpoint to resume from.

        Returns:
            The final outcome of the resumed execution.

        Raises:
            PipelineCheckpointError: If no pipeline for
                ``checkpoint.pipeline_id`` is currently tracked by this
                manager.
        """
        pipeline = self._require_pipeline(
            checkpoint.pipeline_id,
            error_cls=PipelineCheckpointError,
        )
        return await pipeline.resume(checkpoint)

    async def retry_pipeline(self, pipeline_id: str) -> PipelineResult:
        """Re-execute a tracked pipeline that is currently in a failed state.

        Args:
            pipeline_id: Identifier of the pipeline execution to retry.

        Returns:
            The final outcome of the retried execution.
        """
        pipeline = self._require_pipeline(pipeline_id)
        return await pipeline.execute()

    async def cancel_pipeline(self, pipeline_id: str) -> None:
        """Cancel a tracked, in-progress pipeline execution.

        Args:
            pipeline_id: Identifier of the pipeline execution to
                cancel.

        Raises:
            PipelineCancellationError: If the pipeline has already
                reached a terminal state.
        """
        pipeline = self._require_pipeline(
            pipeline_id,
            error_cls=PipelineCancellationError,
        )
        cancel_execution = getattr(pipeline, "cancel_execution", None)
        if callable(cancel_execution):
            if pipeline.current_state.is_terminal and pipeline.current_state.value != "cancelled":
                raise PipelineCancellationError(
                    "Cannot cancel a pipeline that has already reached a "
                    "terminal state.",
                    pipeline_id=pipeline_id,
                )
            # VideoPipeline owns its active task and waits for it to unwind
            # before releasing storage/service references.
            await cancel_execution()
            return

        if pipeline.current_state.is_terminal:
            raise PipelineCancellationError(
                "Cannot cancel a pipeline that has already reached a "
                "terminal state.",
                pipeline_id=pipeline_id,
            )

        engine = getattr(pipeline, "_engine", None)
        if engine is not None and hasattr(engine, "cancel"):
            engine.cancel()
        if not pipeline._state_machine.is_terminal:  # noqa: SLF001
            from app.pipelines.states import PipelineState
            pipeline._state_machine.transition(PipelineState.CANCELLED)  # noqa: SLF001
        if pipeline.is_initialized:
            await pipeline.shutdown()

    def get_status(self, pipeline_id: str) -> PipelineProgress:
        """Return the current progress of a tracked pipeline execution.

        Args:
            pipeline_id: Identifier of the pipeline execution.

        Returns:
            A progress snapshot describing the pipeline's current
            state.
        """
        pipeline = self._require_pipeline(pipeline_id)
        engine = getattr(pipeline, "_engine", None)
        if engine is not None and hasattr(engine, "get_progress"):
            return engine.get_progress(pipeline._state_machine)  # noqa: SLF001
        return build_pipeline_progress(pipeline_id, pipeline._state_machine)  # noqa: SLF001

    async def shutdown(self) -> None:
        """Shut down and clear every tracked pipeline instance.

        Safe to call even if no pipelines were ever started.
        """
        async with self._lock:
            for pipeline in self._pipelines.values():
                if pipeline.is_initialized:
                    await pipeline.shutdown()
            self._pipelines.clear()

    def _require_pipeline(
        self,
        pipeline_id: str,
        *,
        error_cls: type[Exception] = PipelineValidationError,
    ) -> BasePipeline:
        """Look up a tracked pipeline instance or raise.

        Args:
            pipeline_id: Identifier of the pipeline execution to look
                up.
            error_cls: Exception type to raise if not found. Accepts
                any of the pipeline exception types, which all share
                the same ``(message, *, pipeline_id=...)`` constructor
                shape.

        Returns:
            The tracked pipeline instance.

        Raises:
            Exception: An instance of ``error_cls`` if no pipeline is
                tracked under ``pipeline_id``.
        """
        pipeline = self._pipelines.get(pipeline_id)
        if pipeline is None:
            raise error_cls(  # type: ignore[call-arg]
                "No pipeline is currently tracked under this id.",
                pipeline_id=pipeline_id,
            )
        return pipeline

    @classmethod
    def _reset_for_testing(cls) -> None:
        """Clear the singleton instance.

        Intended for use by test suites in later phases to obtain a
        clean ``PipelineManager`` between test cases. Not used by
        application code.
        """
        cls._instance = None


async def get_pipeline_manager() -> PipelineManager:
    """Return the process-wide :class:`PipelineManager` singleton.

    This is the entry point the rest of the application should import
    instead of touching :class:`PipelineManager` directly.

    Returns:
        The shared :class:`PipelineManager` instance.
    """
    # Lazily register concrete pipeline implementations to avoid circular imports
    from app.pipelines.implementations import VideoPipeline  # noqa: F401 - registers via side effect
    return await PipelineManager.get_instance()
