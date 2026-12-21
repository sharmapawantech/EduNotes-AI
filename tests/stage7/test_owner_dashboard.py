"""Owner dashboard statistics are computed from the database, not guessed."""

from __future__ import annotations

from types import SimpleNamespace

from app.services.video_service import VideoService


def _insert(db, vid: int, status: str, published: bool) -> None:
    db.execute(
        "INSERT INTO videos (id, filename, title, status, is_published, created_at, updated_at) "
        "VALUES (:i, 'f.mp4', :t, :s, :p, now(), now())",
        i=vid, t=f"V{vid}", s=status, p=published,
    )


async def test_dashboard_counts_match_the_database(session_factory, db):
    for vid, status, published in [
        (1, "ready", True), (2, "ready", True), (3, "ready", False),
        (4, "processing", False), (5, "pending", False),
        (6, "failed", False), (7, "failed", False),
    ]:
        _insert(db, vid, status, published)
    db.execute("INSERT INTO folders (id, name, created_at, updated_at) VALUES (1, 'A', now(), now()), (2, 'B', now(), now())")

    service = VideoService(session_factory=session_factory, storage=SimpleNamespace(), pipeline_manager=SimpleNamespace())
    stats = (await service.dashboard_stats()).data

    assert stats["total_videos"] == 7
    assert stats["total_folders"] == 2
    assert stats["published_videos"] == 2 and stats["unpublished_videos"] == 5
    assert stats["ready_videos"] == 3
    assert stats["processing_videos"] == 2, "pending + processing are both 'in progress' for the owner"
    assert stats["failed_videos"] == 2
    assert len(stats["recent_videos"]) == 7
    assert stats["ready_videos"] + stats["processing_videos"] + stats["failed_videos"] == stats["total_videos"]


async def test_dashboard_with_an_empty_library(session_factory, db):
    service = VideoService(session_factory=session_factory, storage=SimpleNamespace(), pipeline_manager=SimpleNamespace())
    stats = (await service.dashboard_stats()).data
    assert (stats["total_videos"], stats["failed_videos"], stats["recent_videos"]) == (0, 0, [])
