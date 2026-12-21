"""Public read-only library, streaming, transcript, and session-scoped study routes.

Every endpoint here strictly enforces ``is_published == True``. Private or
unpublished videos return ``404 Not Found`` so their existence and metadata
are never disclosed to anonymous visitors.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.api.auth import (
    VISITOR_SESSION_COOKIE,
    create_visitor_session_token,
    hash_session_token,
    verify_visitor_session_token,
)
from app.api.dependencies import (
    get_folder_service,
    get_retrieval_service,
    get_study_session,
    get_video_service,
)
from app.api.rate_limit import rate_limit
from app.config import get_settings
from app.repositories.study_material_repository import StudyMaterialRepository
from app.schemas.folder import FolderListResponse, FolderResponse
from app.schemas.video import (
    PublicVideoListResponse,
    PublicVideoResponse,
    TranscriptSegmentItem,
    TranscriptSegmentsResponse,
    parse_chapters_json,
)
from app.schemas.search import SearchResponse, SearchResultItem
from app.services import FolderService, ResourceNotFound, RetrievalService, VideoService
from app.services.quiz_grading import InvalidQuizSubmission, grade_submission
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = ["router"]

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/public",
    tags=["Public Library"],
    dependencies=[Depends(rate_limit("public", limit_attr="rate_limit_public_per_minute"))],
)


class PublicSessionResponse(BaseModel):
    session_token: str
    active: bool = True


class PublicQuizSubmitAnswer(BaseModel):
    question_id: int
    selected_option: str = Field(pattern="^[ABCDabcd]$")


class PublicQuizSubmitRequest(BaseModel):
    answers: list[PublicQuizSubmitAnswer] = Field(min_length=1, max_length=200)


def _to_public_video(video: Any, folder_names: dict[int, str]) -> PublicVideoResponse:
    folder_id = getattr(video, "folder_id", None)
    return PublicVideoResponse(
        id=video.id,
        title=video.title,
        description=getattr(video, "description", None),
        folder_id=folder_id,
        folder_name=folder_names.get(folder_id) if folder_id is not None else None,
        duration_seconds=getattr(video, "duration_seconds", None),
        summary=getattr(video, "summary", None),
        chapters=parse_chapters_json(getattr(video, "chapters_json", None)),
        is_published=bool(video.is_published),
        published_at=getattr(video, "published_at", None),
        created_at=video.created_at,
        status=video.status,
    )


async def _ensure_published_video(video_service: VideoService, video_id: int) -> Any:
    try:
        result = await video_service.fetch(video_id=video_id)
    except ResourceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found.") from exc
    video = result.data
    if video is None or not video.is_published:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found.")
    return video


def _get_or_issue_visitor_session(request: Request, response: Response) -> tuple[str, str]:
    settings = get_settings()
    raw = request.cookies.get(VISITOR_SESSION_COOKIE) or request.headers.get("X-Visitor-Session")
    verified = verify_visitor_session_token(raw, settings=settings)
    if not verified:
        verified = create_visitor_session_token(settings=settings)
        response.set_cookie(
            key=VISITOR_SESSION_COOKIE,
            value=verified,
            httponly=True,
            samesite="lax",
            secure=(settings.application.environment == "production"),
            max_age=60 * 60 * 24 * 30,
        )
    return verified, hash_session_token(verified)


@router.post(
    "/session",
    response_model=PublicSessionResponse,
    summary="Issue or verify an anonymous visitor session token",
)
async def init_visitor_session(request: Request, response: Response) -> PublicSessionResponse:
    token, _ = _get_or_issue_visitor_session(request, response)
    return PublicSessionResponse(session_token=token, active=True)


@router.get(
    "/folders",
    response_model=FolderListResponse,
    summary="List folders containing published videos",
)
async def list_public_folders(
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    search: Annotated[Optional[str], Query()] = None,
) -> FolderListResponse:
    result = await folder_service.list(search=search, published_only=True, limit=200)
    items = [
        FolderResponse(
            id=s.folder.id,
            name=s.folder.name,
            description=s.folder.description,
            parent_id=s.folder.parent_id,
            video_count=s.published_video_count,
            published_video_count=s.published_video_count,
            created_at=s.folder.created_at,
            updated_at=s.folder.updated_at,
        )
        for s in (result.data or [])
    ]
    return FolderListResponse(items=items)


@router.get(
    "/folders/{folder_id}",
    response_model=FolderResponse,
    summary="Fetch a public folder (only if it contains published videos)",
)
async def get_public_folder(
    folder_id: int,
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
) -> FolderResponse:
    try:
        result = await folder_service.fetch(folder_id=folder_id)
    except ResourceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found.") from exc
    s = result.data
    if s is None or s.published_video_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found.")
    return FolderResponse(
        id=s.folder.id,
        name=s.folder.name,
        description=s.folder.description,
        parent_id=s.folder.parent_id,
        video_count=s.published_video_count,
        published_video_count=s.published_video_count,
        created_at=s.folder.created_at,
        updated_at=s.folder.updated_at,
    )


@router.get(
    "/videos",
    response_model=PublicVideoListResponse,
    summary="Browse published videos with search, folder filter, sorting, and pagination",
)
async def list_public_videos(
    video_service: Annotated[VideoService, Depends(get_video_service)],
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
    search: Annotated[Optional[str], Query(max_length=200)] = None,
    folder_id: Annotated[Optional[int], Query(ge=1)] = None,
    sort: Annotated[str, Query(pattern="^(newest|oldest|title|title_desc|published)$")] = "published",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PublicVideoListResponse:
    result = await video_service.list_filtered(
        folder_id=folder_id,
        is_published=True,
        search=search,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    items, total = result.data  # type: ignore[misc]
    folders_result = await folder_service.list(published_only=True, limit=500)
    folder_names = {s.folder.id: s.folder.name for s in (folders_result.data or [])}
    return PublicVideoListResponse(
        items=[_to_public_video(v, folder_names) for v in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/videos/{video_id}",
    response_model=PublicVideoResponse,
    summary="Fetch a single published video",
)
async def get_public_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    folder_service: Annotated[FolderService, Depends(get_folder_service)],
) -> PublicVideoResponse:
    video = await _ensure_published_video(video_service, video_id)
    folder_names: dict[int, str] = {}
    if video.folder_id is not None:
        try:
            f_res = await folder_service.fetch(folder_id=video.folder_id)
            if f_res.data:
                folder_names[video.folder_id] = f_res.data.folder.name
        except ResourceNotFound:
            pass
    return _to_public_video(video, folder_names)


@router.get(
    "/videos/{video_id}/stream",
    summary="Stream a published video with HTTP Range support",
)
async def stream_public_video(
    video_id: int,
    request: Request,
    video_service: Annotated[VideoService, Depends(get_video_service)],
):
    await _ensure_published_video(video_service, video_id)
    from app.api.v1.videos import stream_video

    return await stream_video(video_id=video_id, request=request, video_service=video_service, current_user=None, token=None)


@router.get(
    "/videos/{video_id}/transcript",
    response_model=TranscriptSegmentsResponse,
    summary="Fetch timestamped transcript for a published video",
)
async def get_public_transcript(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
) -> TranscriptSegmentsResponse:
    await _ensure_published_video(video_service, video_id)
    result = await video_service.get_transcript_segments(video_id=video_id)
    data = result.data or {}
    return TranscriptSegmentsResponse(
        video_id=video_id,
        language=str(data.get("language") or "en"),
        full_text=str(data.get("full_text") or ""),
        segments=[
            TranscriptSegmentItem(
                start=float(s["start"]),
                end=float(s["end"]),
                text=str(s["text"]),
            )
            for s in data.get("segments", [])
        ],
    )


@router.get(
    "/search",
    response_model=SearchResponse,
    summary="Search the published knowledge library",
    description="Searches titles, descriptions and transcript passages of PUBLISHED videos only. "
    "Results are grouped per video with the matching excerpt and timestamp.",
    dependencies=[Depends(rate_limit("search", limit_attr="rate_limit_search_per_minute"))],
)
async def search_library(
    retrieval_service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    q: Annotated[str, Query(min_length=2, max_length=200, description="What to look for.")],
    folder_id: Annotated[Optional[int], Query(ge=1, description="Restrict the search to one folder.")] = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchResponse:
    result = await retrieval_service.search_library(query=q.strip(), folder_id=folder_id, limit=limit)
    data = result.data
    return SearchResponse(
        query=q.strip(),
        total=len(data["results"]),
        results=[SearchResultItem(**item) for item in data["results"]],
        semantic_available=data["semantic_available"],
    )


@router.get(
    "/videos/{video_id}/flashcards",
    summary="Fetch generated flashcards for a published video",
)
async def get_public_flashcards(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    session: Annotated[AsyncSession, Depends(get_study_session)],
) -> dict[str, Any]:
    await _ensure_published_video(video_service, video_id)
    rows = await StudyMaterialRepository(session).list_video_flashcards(video_id)
    return {
        "video_id": video_id,
        "cards": [
            {
                "card_id": int(r["id"]),
                "front": r["front"],
                "back": r["back"],
                "card_type": r["type"],
                "difficulty": r["difficulty"],
                "source": r["chunk_source"],
            }
            for r in rows
        ],
    }


@router.get(
    "/videos/{video_id}/quiz",
    summary="Fetch generated quiz questions (without answers) for a published video",
)
async def get_public_quiz(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    session: Annotated[AsyncSession, Depends(get_study_session)],
) -> dict[str, Any]:
    await _ensure_published_video(video_service, video_id)
    repo = StudyMaterialRepository(session)
    quiz = await repo.get_video_quiz(video_id)
    if not quiz:
        return {"video_id": video_id, "quiz_id": None, "title": None, "questions": []}
    questions = await repo.list_quiz_questions(int(quiz["id"]))
    return {
        "video_id": video_id,
        "quiz_id": int(quiz["id"]),
        "title": quiz["title"],
        "questions": [
            {
                "question_id": int(q["id"]),
                "index": idx,
                "question": q["question"],
                "options": {
                    "A": q["option_a"],
                    "B": q["option_b"],
                    "C": q["option_c"],
                    "D": q["option_d"],
                },
                "difficulty": q["difficulty"],
            }
            for idx, q in enumerate(questions, start=1)
        ],
    }


@router.post(
    "/videos/{video_id}/quiz/submit",
    summary="Submit a session-scoped quiz attempt for a published video",
    dependencies=[Depends(rate_limit("quiz_submit", limit_attr="rate_limit_chat_per_minute"))],
)
async def submit_public_quiz(
    video_id: int,
    payload: PublicQuizSubmitRequest,
    request: Request,
    response: Response,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    session: Annotated[AsyncSession, Depends(get_study_session)],
) -> dict[str, Any]:
    await _ensure_published_video(video_service, video_id)
    _, session_hash = _get_or_issue_visitor_session(request, response)

    repo = StudyMaterialRepository(session)
    quiz = await repo.get_video_quiz(video_id)
    if not quiz:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No quiz available for this video.")
    quiz_id = int(quiz["id"])

    # Grading happens on the server, against this video's own answer key.
    try:
        graded = grade_submission(
            await repo.get_answer_key(quiz_id),
            [(a.question_id, a.selected_option) for a in payload.answers],
        )
    except InvalidQuizSubmission as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    await repo.record_attempt(
        quiz_id=quiz_id,
        session_hash=session_hash,
        score=graded.score,
        total=graded.total,
        passed=graded.passed,
        answers=graded.stored_answers,
    )
    await session.commit()

    return {
        "video_id": video_id,
        "quiz_id": quiz_id,
        "score": graded.score,
        "total_questions": graded.total,
        "answered": graded.answered,
        "percentage": graded.percentage,
        "passed": graded.passed,
        "results": graded.results,
    }
