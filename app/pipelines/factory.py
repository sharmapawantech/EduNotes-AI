"""Pipeline factory.

This module is the **only** place in the codebase responsible for
deciding which pipeline implementation to construct for a given
:class:`~app.pipelines.types.PipelineType` and context. Mirrors
``app.providers.factory`` and ``app.storage.factory``.

Construction only wires a context and retry policy into a pipeline
instance — it never calls
:meth:`~app.pipelines.base.BasePipeline.execute`, performs I/O, or
contains any business logic.
"""

from __future__ import annotations

from typing import Optional

from app.pipelines.base import BasePipeline
from app.pipelines.context import PipelineContext
from app.pipelines.registry import get_pipeline_class
from app.pipelines.types import RetryPolicy

_DEFAULT_RETRY_POLICY = RetryPolicy()


def create_pipeline(
    context: PipelineContext,
    *,
    retry_policy: Optional[RetryPolicy] = None,
) -> BasePipeline:
    """Construct the pipeline implementation for ``context.pipeline_type``.

    Args:
        context: Identifying context for the execution. Determines
            which registered pipeline class is instantiated.
        retry_policy: Retry policy to configure the pipeline with.
            Defaults to a standard :class:`~app.pipelines.types.RetryPolicy`
            when omitted.

    Returns:
        An un-initialized pipeline instance for ``context.pipeline_type``.
        Callers are responsible for awaiting
        :meth:`~app.pipelines.base.BasePipeline.initialize` and
        :meth:`~app.pipelines.base.BasePipeline.validate` before
        calling :meth:`~app.pipelines.base.BasePipeline.execute`.

    Raises:
        PipelineValidationError: If ``context.pipeline_type`` has no
            registered pipeline class yet.
    """
    pipeline_class = get_pipeline_class(context.pipeline_type)
    return pipeline_class(
        context=context,
        retry_policy=retry_policy or _DEFAULT_RETRY_POLICY,
    )
