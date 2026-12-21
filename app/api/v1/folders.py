"""Owner-only folder management routes."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_folder_service, require_owner
from app.database.models.user import User
from app.schemas.common import MessageResponse
from app.schemas.folder import (
    FolderCreateRequest,
    FolderListResponse,
    FolderResponse,
    FolderUpdateRequest,
)
from app.services import FolderService, FolderSummary

__all__ = ["router"]

router = APIRouter(prefix="/folders", tags=["Folders"])


def _to_response(summary: FolderSummary) -> FolderResponse:
    folder = summary.folder
    return FolderResponse(
        id=folder.id,
        name=folder.name,
        description=folder.description,
        parent_id=folder.parent_id,
        video_count=summary.video_count,
        published_video_count=summary.published_video_count,
        created_at=folder.created_at,
        updated_at=folder.updated_at,
    )


@router.post(
    "",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a folder (owner only)",
)
async def create_folder(
    payload: FolderCreateRequest,
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    owner: Annotated[User, Depends(require_owner)],
) -> FolderResponse:
    result = await folder_service.create(
        name=payload.name,
        description=payload.description,
        parent_id=payload.parent_id,
        owner_id=owner.id,
    )
    return _to_response(result.data)  # type: ignore[arg-type]


@router.get(
    "",
    response_model=FolderListResponse,
    summary="List all folders with video counts (owner only)",
)
async def list_folders(
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    _owner: Annotated[User, Depends(require_owner)],
    search: Annotated[Optional[str], Query(description="Search folders by name or description.")] = None,
    parent_id: Annotated[Optional[int], Query(description="Filter by parent folder id.")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
) -> FolderListResponse:
    result = await folder_service.list(search=search, parent_id=parent_id, offset=offset, limit=limit)
    return FolderListResponse(items=[_to_response(s) for s in (result.data or [])])


@router.get(
    "/{folder_id}",
    response_model=FolderResponse,
    summary="Fetch a single folder (owner only)",
)
async def get_folder(
    folder_id: int,
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> FolderResponse:
    result = await folder_service.fetch(folder_id=folder_id)
    return _to_response(result.data)  # type: ignore[arg-type]


@router.patch(
    "/{folder_id}",
    response_model=FolderResponse,
    summary="Rename or update a folder (owner only)",
)
async def update_folder(
    folder_id: int,
    payload: FolderUpdateRequest,
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> FolderResponse:
    fields_set = payload.model_fields_set
    result = await folder_service.update(
        folder_id=folder_id,
        name=payload.name if "name" in fields_set else None,
        description=payload.description if "description" in fields_set else None,
        parent_id=payload.parent_id if "parent_id" in fields_set else None,
        update_parent=("parent_id" in fields_set),
    )
    return _to_response(result.data)  # type: ignore[arg-type]


@router.delete(
    "/{folder_id}",
    response_model=MessageResponse,
    summary="Delete a folder safely (owner only)",
    description="Detaches videos from the folder without deleting original video files or FAISS records.",
)
async def delete_folder(
    folder_id: int,
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> MessageResponse:
    result = await folder_service.delete(folder_id=folder_id)
    return MessageResponse(
        success=result.success,
        message=result.message,
        operation=result.operation,
        duration_ms=result.duration_ms,
    )
