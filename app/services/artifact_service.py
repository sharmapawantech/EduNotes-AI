"""Business orchestration for the generated-artifact lifecycle.

``ArtifactService`` coordinates persisting
:class:`~app.database.models.artifact.Artifact` metadata rows (via
:class:`~app.repositories.artifact_repository.ArtifactRepository`)
alongside the artifact's actual bytes in the Storage Layer. It never
generates artifact content itself — callers (other services) hand it
already-produced bytes to store and track.
"""

from __future__ import annotations

from typing import Optional

from app.database.models.artifact import Artifact
from app.database.session import SessionFactory
from app.repositories import ArtifactRepository, UnitOfWork
from app.services.base import BaseService
from app.services.exceptions import ExecutionError, ResourceNotFound, ValidationError
from app.services.types import ExecutionState, OperationResult, ServiceResult
from app.storage import BaseStorage

__all__ = ["ArtifactService"]

# Object-storage key prefix every artifact's bytes are stored under.
ARTIFACT_STORAGE_PREFIX = "artifacts"

STATUS_PENDING = "pending"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"


class ArtifactService(BaseService):
    """Orchestrates the storage, metadata, and cleanup of generated artifacts."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: BaseStorage,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            session_factory: Shared database session factory, used to
                open a :class:`~app.repositories.unit_of_work.UnitOfWork`
                per operation.
            storage: The active storage backend artifact bytes are
                uploaded to and deleted from.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="artifact",
            description="Stores, tracks, and cleans up generated video artifacts.",
            dependencies=("session_factory", "storage"),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")
        self._storage = self._require_dependency(storage, "storage")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _object_key(self, video_id: int, artifact_type: str) -> str:
        """Build the storage key an artifact's bytes are stored under.

        Args:
            video_id: Primary key of the owning video.
            artifact_type: The artifact's type (e.g. ``"summary"``).

        Returns:
            The storage key, prefixed with :data:`ARTIFACT_STORAGE_PREFIX`.
        """
        return f"{ARTIFACT_STORAGE_PREFIX}/{video_id}/{artifact_type}"

    async def _get_artifact_or_raise(self, repo: ArtifactRepository, artifact_id: int) -> Artifact:
        """Fetch an artifact by id, raising a service-layer error if missing.

        Args:
            repo: The artifact repository to query.
            artifact_id: Primary key of the artifact to fetch.

        Returns:
            The matching artifact.

        Raises:
            ResourceNotFound: If no artifact exists with
                ``artifact_id``.
        """
        artifact = await repo.get_by_id(artifact_id)
        if artifact is None:
            raise ResourceNotFound(
                f"No artifact found with id={artifact_id!r}.",
                service_name=self.name,
                resource_id=artifact_id,
            )
        return artifact

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def create(
        self,
        *,
        video_id: int,
        artifact_type: str,
        data: bytes,
        content_type: Optional[str] = None,
    ) -> ServiceResult[Artifact]:
        """Store an artifact's bytes and create its tracking record.

        Args:
            video_id: Primary key of the owning video.
            artifact_type: The artifact's type (e.g.
                ``"transcript_export"``, ``"summary"``).
            data: The artifact's raw bytes.
            content_type: MIME type of the artifact, if known.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            created artifact record, with ``status="completed"``.

        Raises:
            ValidationError: If ``artifact_type`` is empty or ``data``
                is empty.
            ExecutionError: If storing the artifact's bytes fails.
        """
        started_at = self._start_operation("create")
        if not artifact_type:
            self._fail_operation("create", started_at, ValueError("empty artifact_type"))
            raise ValidationError("artifact_type must not be empty.", service_name=self.name)
        if not data:
            self._fail_operation("create", started_at, ValueError("empty data"))
            raise ValidationError("data must not be empty.", service_name=self.name)

        object_key = self._object_key(video_id, artifact_type)
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(ArtifactRepository, Artifact)
            artifact = await repo.create(
                Artifact(video_id=video_id, type=artifact_type, status=STATUS_PENDING)
            )

            try:
                await self._storage.upload(object_key, data, content_type=content_type)
            except Exception as exc:  # noqa: BLE001 - normalized into ExecutionError below
                await repo.update_status(artifact.id, STATUS_FAILED)
                await uow.commit()
                self._fail_operation("create", started_at, exc)
                raise ExecutionError(f"Failed to store artifact bytes: {exc}", service_name=self.name) from exc

            artifact = await repo.update(artifact.id, status=STATUS_COMPLETED, object_key=object_key)
            await uow.commit()

        self._complete_operation("create", started_at)
        return ServiceResult.ok(artifact, started_at=started_at)

    async def update(self, *, artifact_id: int, status: str) -> ServiceResult[Artifact]:
        """Transition an artifact's lifecycle status.

        Args:
            artifact_id: Primary key of the artifact to update.
            status: The new status value.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            updated artifact.

        Raises:
            ResourceNotFound: If no artifact exists with
                ``artifact_id``.
        """
        started_at = self._start_operation("update")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(ArtifactRepository, Artifact)
            await self._get_artifact_or_raise(repo, artifact_id)
            artifact = await repo.update_status(artifact_id, status)
            await uow.commit()

        self._complete_operation("update", started_at)
        return ServiceResult.ok(artifact, started_at=started_at)  # type: ignore[arg-type]

    async def delete(self, *, artifact_id: int) -> OperationResult:
        """Delete an artifact's storage object and tracking record.

        Args:
            artifact_id: Primary key of the artifact to delete.

        Returns:
            The outcome of the deletion.

        Raises:
            ResourceNotFound: If no artifact exists with
                ``artifact_id``.
        """
        started_at = self._start_operation("delete")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(ArtifactRepository, Artifact)
            artifact = await self._get_artifact_or_raise(repo, artifact_id)
            if artifact.object_key:
                await self._storage.delete(artifact.object_key)
            await repo.delete(artifact_id)
            await uow.commit()

        duration_ms = self._complete_operation("delete", started_at)
        return OperationResult(
            operation="delete",
            success=True,
            message=f"Artifact {artifact_id} deleted.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )

    async def fetch(self, *, artifact_id: int) -> ServiceResult[Artifact]:
        """Fetch a single artifact's tracking record.

        Args:
            artifact_id: Primary key of the artifact to fetch.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            artifact.

        Raises:
            ResourceNotFound: If no artifact exists with
                ``artifact_id``.
        """
        started_at = self._start_operation("fetch")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(ArtifactRepository, Artifact)
            artifact = await self._get_artifact_or_raise(repo, artifact_id)

        self._complete_operation("fetch", started_at)
        return ServiceResult.ok(artifact, started_at=started_at)

    async def cleanup(self, *, video_id: int) -> OperationResult:
        """Delete every artifact (storage bytes and records) for a video.

        Args:
            video_id: Primary key of the owning video.

        Returns:
            The outcome of the cleanup, with the number of artifacts
            removed in :attr:`~app.services.types.OperationResult.message`.
        """
        started_at = self._start_operation("cleanup")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(ArtifactRepository, Artifact)
            artifacts = await repo.find_by_video(video_id, limit=1_000_000)
            for artifact in artifacts:
                if artifact.object_key:
                    await self._storage.delete(artifact.object_key)
            removed = await repo.delete_by_video(video_id)
            await uow.commit()

        duration_ms = self._complete_operation("cleanup", started_at)
        return OperationResult(
            operation="cleanup",
            success=True,
            message=f"Removed {removed} artifact(s) for video_id={video_id!r}.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )
