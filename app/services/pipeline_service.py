"""Business orchestration for pipeline execution and monitoring.

``PipelineService`` is a thin orchestration layer over
:class:`~app.pipelines.manager.PipelineManager`: it starts, retries,
cancels, and reports pipeline status. Stage logic lives in registered
:class:`~app.pipelines.base.BasePipeline` implementations such as
``VideoPipeline``.
"""

from __future__ import annotations

from typing import Optional, TYPE_CHECKING

from app.pipelines.exceptions import PipelineError
from app.services.base import BaseService
from app.services.exceptions import ExecutionError
from app.services.types import ExecutionState, OperationResult, ServiceResult

if TYPE_CHECKING:
    from app.pipelines import (
        PipelineContext,
        PipelineManager,
        PipelineProgress,
        PipelineResult,
        RetryPolicy,
    )

__all__ = ["PipelineService"]


class PipelineService(BaseService):
    """Orchestrates starting, retrying, cancelling, and monitoring pipelines."""

    def __init__(
        self,
        *,
        pipeline_manager: "PipelineManager",
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            pipeline_manager: Manager used to start, resume, retry,
                cancel, and check the status of pipeline executions.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="pipeline",
            description="Starts, retries, cancels, and monitors pipeline executions.",
            dependencies=("pipeline_manager",),
            settings=settings,
        )
        self._pipeline_manager = self._require_dependency(pipeline_manager, "pipeline_manager")

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self,
        *,
        context: "PipelineContext",
        retry_policy: Optional["RetryPolicy"] = None,
    ) -> ServiceResult["PipelineResult"]:
        """Start a new pipeline execution.

        Args:
            context: Identifying context for the execution (e.g. a
                :class:`~app.pipelines.context.VideoPipelineContext`).
            retry_policy: Retry policy to configure the pipeline with.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            pipeline's final outcome.

        Raises:
            ExecutionError: If no pipeline implementation is
                registered for ``context.pipeline_type``, if a
                pipeline with ``context.pipeline_id`` is already
                tracked, or if the execution itself fails.
        """
        started_at = self._start_operation("execute")
        try:
            result = await self._pipeline_manager.start_pipeline(context, retry_policy=retry_policy)
        except PipelineError as exc:
            self._fail_operation("execute", started_at, exc)
            raise ExecutionError(f"Pipeline execution failed: {exc}", service_name=self.name) from exc

        self._complete_operation("execute", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def retry(self, *, pipeline_id: str) -> ServiceResult["PipelineResult"]:
        """Re-execute a tracked pipeline that previously failed.

        Args:
            pipeline_id: Identifier of the pipeline execution to
                retry.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            retried execution's outcome.

        Raises:
            ExecutionError: If no pipeline is tracked under
                ``pipeline_id``, or the retried execution fails.
        """
        started_at = self._start_operation("retry")
        try:
            result = await self._pipeline_manager.retry_pipeline(pipeline_id)
        except PipelineError as exc:
            self._fail_operation("retry", started_at, exc)
            raise ExecutionError(f"Pipeline retry failed: {exc}", service_name=self.name) from exc

        self._complete_operation("retry", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def cancel(self, *, pipeline_id: str) -> OperationResult:
        """Cancel a tracked, in-progress pipeline execution.

        Args:
            pipeline_id: Identifier of the pipeline execution to
                cancel.

        Returns:
            The outcome of the cancellation.
        """
        started_at = self._start_operation("cancel")
        try:
            await self._pipeline_manager.cancel_pipeline(pipeline_id)
        except PipelineError as exc:
            duration_ms = self._fail_operation("cancel", started_at, exc)
            return OperationResult(
                operation="cancel",
                success=False,
                message=str(exc),
                execution_state=ExecutionState.FAILED,
                duration_ms=duration_ms,
            )

        duration_ms = self._complete_operation("cancel", started_at)
        return OperationResult(
            operation="cancel",
            success=True,
            message=f"Pipeline {pipeline_id} cancelled.",
            execution_state=ExecutionState.CANCELLED,
            duration_ms=duration_ms,
        )

    async def status(self, *, pipeline_id: str) -> ServiceResult["PipelineProgress"]:
        """Fetch a tracked pipeline execution's current progress.

        Args:
            pipeline_id: Identifier of the pipeline execution.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            pipeline's progress snapshot.

        Raises:
            ExecutionError: If no pipeline is tracked under
                ``pipeline_id``.
        """
        started_at = self._start_operation("status")
        try:
            progress = self._pipeline_manager.get_status(pipeline_id)
        except PipelineError as exc:
            self._fail_operation("status", started_at, exc)
            raise ExecutionError(f"Fetching pipeline status failed: {exc}", service_name=self.name) from exc

        self._complete_operation("status", started_at)
        return ServiceResult.ok(progress, started_at=started_at)
