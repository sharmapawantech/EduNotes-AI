"""Aggregates every versioned resource router under one API router.

:func:`app.main.create_app` mounts the router this module builds at
the application's versioned prefix (``/api/v1``), so every module in
:mod:`app.api.v1` only needs to define paths relative to its own
resource.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    owner,
    courses,
    flashcards,
    folders,
    health,
    public,
    quizzes,
    retrieval,
    reviews,
    transcripts,
    upload,
    users,
    videos,
    websocket,
)

__all__ = ["api_router"]

api_router = APIRouter()

# Health/liveness/readiness are unauthenticated and intentionally
# mounted without a version prefix at the top level in
# app.main.create_app, so they are registered separately there —
# not included in this versioned aggregate.
api_router.include_router(public.router)
api_router.include_router(folders.router)
api_router.include_router(upload.router)
api_router.include_router(videos.router)
api_router.include_router(websocket.router)
api_router.include_router(transcripts.router)
api_router.include_router(retrieval.router)
api_router.include_router(quizzes.router)
api_router.include_router(flashcards.router)
api_router.include_router(reviews.router, deprecated=True)  # legacy spaced-repetition routes
api_router.include_router(courses.router, deprecated=True)  # legacy LMS routes, kept for compatibility
api_router.include_router(users.router)
api_router.include_router(owner.router)

# Exposed so app.main can mount health checks at both the versioned
# prefix and the bare root, matching common infra conventions (some
# load balancers expect /health at the root).
health_router = health.router
