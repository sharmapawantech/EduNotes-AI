"""Personal owner dashboard statistics routes.

Multi-user admin user management and teacher approval workflows have been
removed for the single-owner platform scope.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_video_service, require_owner
from app.database.models.user import User
from app.schemas.video import DashboardStatsResponse, VideoResponse
from app.services import VideoService

__all__ = ["router"]

router = APIRouter(prefix="/owner", tags=["Owner"])


@router.get(
    "/dashboard",
    response_model=DashboardStatsResponse,
    summary="Get personal owner dashboard statistics",
)
async def get_owner_dashboard(
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> DashboardStatsResponse:
    """Return video, folder, publication, processing, and failure counts."""
    result = await video_service.dashboard_stats()
    data = result.data or {}
    return DashboardStatsResponse(
        total_videos=int(data.get("total_videos", 0)),
        total_folders=int(data.get("total_folders", 0)),
        published_videos=int(data.get("published_videos", 0)),
        unpublished_videos=int(data.get("unpublished_videos", 0)),
        processing_videos=int(data.get("processing_videos", 0)),
        ready_videos=int(data.get("ready_videos", 0)),
        failed_videos=int(data.get("failed_videos", 0)),
        recent_videos=[VideoResponse.from_video(v) for v in data.get("recent_videos", [])],
    )
