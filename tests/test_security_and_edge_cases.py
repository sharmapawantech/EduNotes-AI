"""Security, path traversal, rate limiting, and pipeline state machine tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api.rate_limit import SlidingWindowRateLimiter
from app.api.v1.upload import _sanitize_filename
from app.pipelines.state_machine import PipelineStateMachine
from app.pipelines.states import PipelineState
from app.storage.implementations.local import LocalStorage


def test_local_storage_blocks_path_traversal(tmp_path: Path):
    storage = LocalStorage(root_path=str(tmp_path / "storage"))
    with pytest.raises(ValueError):
        storage._resolve("../../etc/passwd")
    with pytest.raises(ValueError):
        storage._resolve("/absolute/path.mp4")
    with pytest.raises(ValueError):
        storage._resolve("")
    resolved = storage._resolve("videos/ok.mp4")
    assert (tmp_path / "storage").resolve() in resolved.parents


def test_filename_sanitization_removes_traversal():
    assert ".." not in _sanitize_filename("../../evil.mp4")
    assert "/" not in _sanitize_filename("dir/sub/lecture.mp4")
    assert "\\" not in _sanitize_filename("C:\\temp\\lecture.mp4")
    assert _sanitize_filename("../../../").endswith(".mp4") or _sanitize_filename("../../../")


@pytest.mark.asyncio
async def test_sliding_window_rate_limiter_enforces_limit():
    limiter = SlidingWindowRateLimiter()

    for _ in range(3):
        await limiter.check(
            "login:1.2.3.4",
            max_requests=3,
            window_seconds=60
        )

    with pytest.raises(HTTPException) as exc_info:
        await limiter.check(
            "login:1.2.3.4",
            max_requests=3,
            window_seconds=60
        )

    assert exc_info.value.status_code == 429
    assert exc_info.value.headers is not None
    assert "Retry-After" in exc_info.value.headers

def test_pipeline_state_machine_forward_path_valid():
    sm = PipelineStateMachine()
    for target in (
        PipelineState.TRANSCRIBING,
        PipelineState.CHUNKING,
        PipelineState.EMBEDDING,
        PipelineState.INDEXING,
        PipelineState.READY_FOR_QUERY,
        PipelineState.GENERATING_QUIZ,
        PipelineState.GENERATING_FLASHCARDS,
        PipelineState.COMPLETED,
    ):
        assert sm.can_transition(target), f"Cannot transition {sm.current_state} -> {target}"
        sm.transition(target)
    assert sm.is_terminal

def test_alembic_revision_chain_integrity():
    m1 = Path("migrations/versions/0001_initial_schema.py").read_text(encoding="utf-8")
    m2 = Path("migrations/versions/0002_legacy_tables.py").read_text(encoding="utf-8")
    m3 = Path("migrations/versions/0003_single_owner_platform.py").read_text(encoding="utf-8")
    assert "revision: str = '0001_initial'" in m1
    assert 'down_revision: Union[str, Sequence[str], None] = "0001_initial"' in m2
    assert 'down_revision: Union[str, Sequence[str], None] = "0002_legacy_tables"' in m3
    assert "drop_table" not in m3
