"""Transcript routes with strict published/owner isolation."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.rate_limit import rate_limit
from app.api.dependencies import (
    get_optional_user,
    get_transcript_service,
    get_video_service,
    require_owner,
)
from app.config.constants import UserRole
from app.database.models.user import User
from app.schemas.common import MessageResponse
from app.schemas.transcript import TranscriptGenerateRequest, TranscriptResponse
from app.services import ResourceNotFound, TranscriptService, VideoService

__all__ = ["router"]

router = APIRouter(prefix="/transcripts", tags=["Transcripts"])


@router.post(
    "/generate",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=TranscriptResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a transcript (owner only)",
)
async def generate_transcript(
    payload: TranscriptGenerateRequest,
    transcript_service: Annotated[TranscriptService, Depends(get_transcript_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> TranscriptResponse:
    kwargs = dict(
        video_id=payload.video_id,
        file_path=payload.file_path,
        language=payload.language,
        task=payload.task,
        model_size=payload.model_size,
    )
    if payload.regenerate:
        result = await transcript_service.regenerate(**kwargs)
    else:
        result = await transcript_service.generate(**kwargs)
    return TranscriptResponse.model_validate(result.data)


@router.get(
    "/{video_id}",
    response_model=TranscriptResponse,
    summary="Fetch a video's transcript (published publicly, unpublished owner only)",
)
async def get_transcript(
    video_id: int,
    transcript_service: Annotated[TranscriptService, Depends(get_transcript_service)],
    video_service: Annotated[VideoService, Depends(get_video_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
) -> TranscriptResponse:
    is_owner = current_user is not None and current_user.role == UserRole.ADMIN.value
    try:
        v_res = await video_service.fetch(video_id=video_id)
    except ResourceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transcript not found.") from exc
    if v_res.data is None or (not is_owner and not v_res.data.is_published):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transcript not found.")

    result = await transcript_service.fetch(video_id=video_id)
    return TranscriptResponse.model_validate(result.data)


@router.delete(
    "/{video_id}",
    response_model=MessageResponse,
    summary="Delete a video's transcript (owner only)",
)
async def delete_transcript(
    video_id: int,
    transcript_service: Annotated[TranscriptService, Depends(get_transcript_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> MessageResponse:
    result = await transcript_service.delete(video_id=video_id)
    return MessageResponse(
        success=result.success,
        message=result.message,
        operation=result.operation,
        duration_ms=result.duration_ms,
    )
