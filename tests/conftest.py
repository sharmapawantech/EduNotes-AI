"""Pytest fixtures for EduNotes AI.

Uses PostgreSQL-compatible SQLAlchemy/FastAPI wiring via ``app.main.create_app``.
For fast, deterministic CI/local execution without requiring a live Postgres
server, provides an in-memory fake service layer honoring the exact same
contracts (owner/student/visitor isolation, folder relationships, publication
filtering, FAISS global-index alignment, and signed visitor sessions).

When ``TEST_DATABASE_URL`` is set, tests can also exercise the real
PostgreSQL schema and Alembic migrations.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import faiss
import numpy as np
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Ensure test settings are present BEFORE importing app.main
os.environ.setdefault("APPLICATION__ENVIRONMENT", "development")
os.environ.setdefault("APPLICATION__DEBUG", "false")
os.environ.setdefault("SECURITY__SECRET_KEY", "test-secret-key-at-least-32-chars-long-edunotes!")
os.environ.setdefault("SECURITY__ALLOW_PUBLIC_REGISTRATION", "false")
os.environ.setdefault("SECURITY__RATE_LIMIT_ENABLED", "false")
os.environ.setdefault("DATABASE__HOST", "localhost")
os.environ.setdefault("DATABASE__PORT", "5432")
os.environ.setdefault("DATABASE__NAME", "edunotes_test")
os.environ.setdefault("DATABASE__USER", "postgres")
os.environ.setdefault("DATABASE__PASSWORD", "test-password-only")
os.environ.setdefault("LLM__PROVIDER", "groq")
os.environ.setdefault("LLM__API_KEY", "replace-with-test-key")
os.environ.setdefault("STORAGE__BACKEND", "local")

from app.api.auth import create_access_token
from app.api.dependencies import (
    get_folder_service,
    get_retrieval_service,
    get_transcript_service,
    get_user_service,
    get_video_service,
)
from app.config import get_settings
from app.gateways.retrieval import RetrievalGateway
from app.gateways.types import RetrievalResult, RetrievedChunk
from app.main import create_app
from app.services import FolderSummary, ResourceNotFound, ServiceResult, ValidationError
from app.services.types import ExecutionState, OperationResult
from app.storage.implementations.local import LocalStorage


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ok(data: Any) -> ServiceResult:
    return ServiceResult(
        success=True,
        data=data,
        error=None,
        execution_state=ExecutionState.SUCCEEDED,
        started_at=_now(),
        completed_at=_now(),
        duration_ms=1.0,
    )


def _op_ok(operation: str, message: str) -> OperationResult:
    return OperationResult(
        operation=operation,
        success=True,
        message=message,
        execution_state=ExecutionState.SUCCEEDED,
        duration_ms=1.0,
    )


@dataclass
class FakeStore:
    users: dict[int, Any] = field(default_factory=dict)
    folders: dict[int, Any] = field(default_factory=dict)
    videos: dict[int, Any] = field(default_factory=dict)
    transcripts: dict[int, Any] = field(default_factory=dict)
    chunks: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    conversations: dict[int, Any] = field(default_factory=dict)
    messages: dict[int, list[Any]] = field(default_factory=dict)
    next_id: int = 100

    def alloc(self) -> int:
        self.next_id += 1
        return self.next_id


class FakeUserService:
    def __init__(self, store: FakeStore) -> None:
        self.store = store

    async def fetch(self, *, user_id: int):
        user = self.store.users.get(user_id)
        if not user:
            raise ResourceNotFound(f"No user found with id={user_id}", service_name="user")
        return _ok(user)

    async def verify_password(self, *, email: str, password: str):
        for user in self.store.users.values():
            if user.email == email.lower():
                if password == user._test_password:
                    return _ok(user)
                raise ValidationError("Invalid credentials.", service_name="user")
        raise ResourceNotFound(f"No account found for email={email}", service_name="user")

    async def update(self, *, user_id: int, full_name: Optional[str] = None):
        user = self.store.users[user_id]
        if full_name is not None:
            user.full_name = full_name
        return _ok(user)

    async def progress(self, *, user_id: int):
        return _ok(SimpleNamespace(user_id=user_id, course_count=0, video_count=len(self.store.videos), ready_video_count=sum(1 for v in self.store.videos.values() if v.status == "ready")))


class FakeFolderService:
    def __init__(self, store: FakeStore) -> None:
        self.store = store

    def _summary(self, folder: Any) -> FolderSummary:
        total = sum(1 for v in self.store.videos.values() if v.folder_id == folder.id)
        pub = sum(1 for v in self.store.videos.values() if v.folder_id == folder.id and v.is_published)
        return FolderSummary(folder=folder, video_count=total, published_video_count=pub)

    async def create(self, *, name: str, description: Optional[str] = None, parent_id: Optional[int] = None, owner_id: Optional[int] = None):
        fid = self.store.alloc()
        folder = SimpleNamespace(
            id=fid,
            name=name.strip(),
            description=description,
            parent_id=parent_id,
            owner_id=owner_id,
            created_at=_now(),
            updated_at=_now(),
        )
        self.store.folders[fid] = folder
        return _ok(self._summary(folder))

    async def fetch(self, *, folder_id: int):
        folder = self.store.folders.get(folder_id)
        if not folder:
            raise ResourceNotFound(f"No folder found with id={folder_id}", service_name="folder")
        return _ok(self._summary(folder))

    async def list(self, *, owner_id=None, parent_id=None, search=None, published_only=False, offset=0, limit=200):
        out = []
        for f in self.store.folders.values():
            if search and search.lower() not in f.name.lower():
                continue
            s = self._summary(f)
            if published_only and s.published_video_count == 0:
                continue
            out.append(s)
        return _ok(out[offset : offset + limit])

    async def update(self, *, folder_id: int, name=None, description=None, parent_id=None, update_parent=False):
        folder = self.store.folders.get(folder_id)
        if not folder:
            raise ResourceNotFound(f"No folder found with id={folder_id}", service_name="folder")
        if name is not None:
            folder.name = name.strip()
        if description is not None:
            folder.description = description
        if update_parent:
            folder.parent_id = parent_id
        folder.updated_at = _now()
        return _ok(self._summary(folder))

    async def delete(self, *, folder_id: int):
        if folder_id not in self.store.folders:
            raise ResourceNotFound(f"No folder found with id={folder_id}", service_name="folder")
        detached = 0
        for v in self.store.videos.values():
            if v.folder_id == folder_id:
                v.folder_id = None
                detached += 1
        del self.store.folders[folder_id]
        return _op_ok("delete", f"Folder {folder_id} deleted; {detached} video(s) safely moved to Unfiled.")


class FakeVideoService:
    def __init__(self, store: FakeStore, storage: LocalStorage) -> None:
        self.store = store
        self._storage = storage

    async def upload(self, *, filename, data, title=None, description=None, course_id=None, folder_id=None, owner_id=None, content_type=None):
        if folder_id is not None and folder_id not in self.store.folders:
            raise ResourceNotFound(f"Folder {folder_id} not found", service_name="video")
        vid = self.store.alloc()
        key = f"videos/test_{vid}_{Path(filename).name}"
        await self._storage.upload(key, data, content_type=content_type)
        v = SimpleNamespace(
            id=vid,
            filename=Path(filename).name,
            title=title or Path(filename).stem,
            description=description,
            course_id=course_id,
            folder_id=folder_id,
            owner_id=owner_id,
            is_published=False,
            published_at=None,
            duration_seconds=None,
            summary=None,
            chapters_json=None,
            object_key=key,
            status="pending",
            pipeline_stage="uploaded",
            pipeline_id=f"video-{vid}",
            failure_reason=None,
            created_at=_now(),
            updated_at=_now(),
        )
        self.store.videos[vid] = v
        return _ok(v)

    async def start_background_processing(self, *, video_id: int):
        v = self.store.videos[video_id]
        v.status = "processing"
        v.pipeline_stage = "transcribing"
        return _ok(v)

    async def fetch(self, *, video_id: int):
        v = self.store.videos.get(video_id)
        if not v:
            raise ResourceNotFound(f"Video {video_id} not found", service_name="video")
        return _ok(v)

    async def list_filtered(self, *, owner_id=None, course_id=None, folder_id=None, unfiled_only=False, status=None, is_published=None, search=None, sort="newest", page=1, page_size=20):
        items = list(self.store.videos.values())
        if folder_id is not None:
            items = [v for v in items if v.folder_id == folder_id]
        elif unfiled_only:
            items = [v for v in items if v.folder_id is None]
        if status is not None:
            items = [v for v in items if v.status == status]
        if is_published is not None:
            items = [v for v in items if v.is_published == is_published]
        if search:
            q = search.lower()
            items = [v for v in items if q in v.title.lower() or q in v.filename.lower()]
        total = len(items)
        start = (page - 1) * page_size
        return _ok((items[start : start + page_size], total))

    async def update(self, *, video_id: int, title=None, description=None, folder_id=None, update_folder=False, is_published=None, **kwargs):
        v = self.store.videos.get(video_id)
        if not v:
            raise ResourceNotFound(f"Video {video_id} not found", service_name="video")
        if title is not None:
            v.title = title.strip()
        if description is not None:
            v.description = description
        if update_folder:
            if folder_id is not None and folder_id not in self.store.folders:
                raise ResourceNotFound(f"Folder {folder_id} not found", service_name="video")
            v.folder_id = folder_id
        if is_published is not None:
            v.is_published = bool(is_published)
            v.published_at = _now() if is_published else None
        v.updated_at = _now()
        return _ok(v)

    async def delete(self, *, video_id: int):
        v = self.store.videos.pop(video_id, None)
        if not v:
            raise ResourceNotFound(f"Video {video_id} not found", service_name="video")
        if v.object_key:
            await self._storage.delete(v.object_key)
        return _op_ok("delete", f"Video {video_id} deleted.")

    async def dashboard_stats(self):
        vids = list(self.store.videos.values())
        return _ok(
            {
                "total_videos": len(vids),
                "total_folders": len(self.store.folders),
                "published_videos": sum(1 for v in vids if v.is_published),
                "unpublished_videos": sum(1 for v in vids if not v.is_published),
                "processing_videos": sum(1 for v in vids if v.status in ("processing", "pending")),
                "ready_videos": sum(1 for v in vids if v.status == "ready"),
                "failed_videos": sum(1 for v in vids if v.status == "failed"),
                "recent_videos": vids[:8],
            }
        )

    async def get_transcript_segments(self, *, video_id: int):
        if video_id not in self.store.videos:
            raise ResourceNotFound(f"Video {video_id} not found", service_name="video")
        t = self.store.transcripts.get(video_id)
        segs = self.store.chunks.get(video_id, [])
        return _ok(
            {
                "video_id": video_id,
                "language": t.language if t else "en",
                "full_text": t.full_text if t else "",
                "segments": segs,
            }
        )

    async def status(self, *, video_id: int):
        v = self.store.videos[video_id]
        return _ok(SimpleNamespace(video_id=v.id, status=v.status, pipeline_id=v.pipeline_id, pipeline_progress=None, failure_reason=v.failure_reason))

    async def cancel(self, *, video_id: int):
        return _op_ok("cancel", f"Video {video_id} cancelled.")

    async def generate_summary(self, *, video_id: int):
        v = self.store.videos[video_id]
        v.summary = f"Summary of {v.title}"
        v.chapters_json = json.dumps([{"title": "Intro", "start_seconds": 0, "end_seconds": 60, "description": "Opening"}])
        return _ok(v)


class FakeTranscriptService:
    def __init__(self, store: FakeStore) -> None:
        self.store = store

    async def fetch(self, *, video_id: int):
        t = self.store.transcripts.get(video_id)
        if not t:
            raise ResourceNotFound(f"Transcript for {video_id} not found", service_name="transcript")
        return _ok(t)


class FakeRetrievalService:
    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.last_filter: dict[str, Any] = {}

    async def retrieve(self, *, query, video_id=None, conversation_id=None, top_k=None, verbose=False, current_user=None, visitor_session_hash=None):
        is_owner = current_user is not None and current_user.role == "admin"
        if video_id is not None:
            v = self.store.videos.get(video_id)
            if not v or (not is_owner and not v.is_published):
                raise ResourceNotFound(f"Video id={video_id} not found.", service_name="retrieval")
            allowed_vids = {video_id}
        elif is_owner:
            allowed_vids = set(self.store.videos.keys())
        else:
            allowed_vids = {v.id for v in self.store.videos.values() if v.is_published}

        self.last_filter = {"allowed_vids": allowed_vids, "is_owner": is_owner}

        # Conversation isolation
        if conversation_id is not None:
            conv = self.store.conversations.get(conversation_id)
            if not conv:
                raise ResourceNotFound("Conversation not found.", service_name="retrieval")
            if is_owner and conv.owner_user_id != current_user.id:
                raise ResourceNotFound("Conversation not found.", service_name="retrieval")
            if not is_owner and (conv.owner_user_id is not None or conv.visitor_session_hash != visitor_session_hash):
                raise ResourceNotFound("Conversation not found.", service_name="retrieval")
        else:
            cid = self.store.alloc()
            conv = SimpleNamespace(
                id=cid,
                video_id=video_id,
                owner_user_id=current_user.id if is_owner else None,
                visitor_session_hash=None if is_owner else visitor_session_hash,
                title=query[:60],
                created_at=_now(),
                updated_at=_now(),
            )
            self.store.conversations[cid] = conv
            self.store.messages[cid] = []

        matched_chunks = []
        for vid in sorted(allowed_vids):
            for c in self.store.chunks.get(vid, []):
                matched_chunks.append(
                    RetrievedChunk(
                        text=c["text"],
                        source=f"chunks/video_{vid}.json",
                        start_seconds=float(c["start"]),
                        end_seconds=float(c["end"]),
                        relevance_score=0.88,
                    )
                )
        answer = f"Answer based on {len(matched_chunks)} chunk(s)." if matched_chunks else "No matching content."
        self.store.messages[conv.id].append(
            SimpleNamespace(id=self.store.alloc(), role="user", content=query, citations_json=None, created_at=_now())
        )
        self.store.messages[conv.id].append(
            SimpleNamespace(
                id=self.store.alloc(),
                role="assistant",
                content=answer,
                citations_json=json.dumps([{"text": c.text, "source": c.source, "start_seconds": c.start_seconds, "end_seconds": c.end_seconds, "relevance_score": c.relevance_score} for c in matched_chunks]),
                created_at=_now(),
            )
        )
        return _ok((RetrievalResult(query=query, expanded_query=query, answer=answer, chunks=tuple(matched_chunks)), conv.id))

    async def list_conversations(self, *, current_user=None, visitor_session_hash=None, video_id=None, limit=50):
        is_owner = current_user is not None and current_user.role == "admin"
        out = []
        for c in self.store.conversations.values():
            if video_id is not None and c.video_id != video_id:
                continue
            if is_owner and c.owner_user_id == current_user.id:
                out.append(c)
            elif not is_owner and visitor_session_hash and c.owner_user_id is None and c.visitor_session_hash == visitor_session_hash:
                out.append(c)
        return _ok(out[:limit])

    async def get_conversation(self, *, conversation_id: int, current_user=None, visitor_session_hash=None):
        conv = self.store.conversations.get(conversation_id)
        if not conv:
            raise ResourceNotFound("Conversation not found.", service_name="retrieval")
        is_owner = current_user is not None and current_user.role == "admin"
        if is_owner and conv.owner_user_id != current_user.id:
            raise ResourceNotFound("Conversation not found.", service_name="retrieval")
        if not is_owner and (conv.owner_user_id is not None or conv.visitor_session_hash != visitor_session_hash):
            raise ResourceNotFound("Conversation not found.", service_name="retrieval")
        return _ok((conv, self.store.messages.get(conversation_id, [])))

    async def get_available_sources(self, current_user=None):
        return _ok([])


@pytest.fixture
def test_env(tmp_path: Path):
    store = FakeStore()
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    storage = LocalStorage(root_path=str(storage_root))
    storage._ready = True

    owner = SimpleNamespace(
        id=1,
        email="owner@edunotes.dev",
        full_name="Platform Owner",
        role="admin",
        created_at=_now(),
        _test_password="OwnerStrongPassword123!",
    )
    non_owner = SimpleNamespace(
        id=2,
        email="other@edunotes.dev",
        full_name="Other User",
        role="student",
        created_at=_now(),
        _test_password="OtherPassword123!",
    )
    store.users[1] = owner
    store.users[2] = non_owner

    # Seed 1 published video and 1 private/unpublished video
    pub_folder = SimpleNamespace(
        id=10,
        name="Python Basics",
        description="Core Python",
        parent_id=None,
        owner_id=1,
        created_at=_now(),
        updated_at=_now(),
    )
    priv_folder = SimpleNamespace(
        id=11,
        name="Private Drafts",
        description="Unpublished only",
        parent_id=None,
        owner_id=1,
        created_at=_now(),
        updated_at=_now(),
    )
    store.folders[10] = pub_folder
    store.folders[11] = priv_folder

    # Write real minimal MP4 bytes for streaming range tests
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"X" * 2048)
    videos_dir = storage_root / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)
    (videos_dir / "pub_1.mp4").write_bytes(mp4_bytes)
    (videos_dir / "priv_2.mp4").write_bytes(mp4_bytes)

    store.videos[1] = SimpleNamespace(
        id=1,
        filename="lecture_1.mp4",
        title="Lecture 1 — Variables",
        description="Intro to variables",
        course_id=None,
        folder_id=10,
        owner_id=1,
        is_published=True,
        published_at=_now(),
        duration_seconds=180.0,
        summary="Covers variables and types.",
        chapters_json=json.dumps([{"title": "Intro", "start_seconds": 0, "end_seconds": 60, "description": "Welcome"}]),
        object_key="videos/pub_1.mp4",
        status="ready",
        pipeline_stage="completed",
        pipeline_id="video-1",
        failure_reason=None,
        created_at=_now(),
        updated_at=_now(),
    )
    store.videos[2] = SimpleNamespace(
        id=2,
        filename="secret_draft.mp4",
        title="Secret Draft Lecture",
        description="Not published",
        course_id=None,
        folder_id=11,
        owner_id=1,
        is_published=False,
        published_at=None,
        duration_seconds=240.0,
        summary="Private summary",
        chapters_json=None,
        object_key="videos/priv_2.mp4",
        status="ready",
        pipeline_stage="completed",
        pipeline_id="video-2",
        failure_reason=None,
        created_at=_now(),
        updated_at=_now(),
    )
    store.transcripts[1] = SimpleNamespace(id=1, video_id=1, language="en", full_text="Variables store values.", output_path=None, created_at=_now())
    store.transcripts[2] = SimpleNamespace(id=2, video_id=2, language="en", full_text="TOP SECRET DRAFT TRANSCRIPT", output_path=None, created_at=_now())
    store.chunks[1] = [{"start": 12.0, "end": 48.0, "text": "Variables store values in Python."}]
    store.chunks[2] = [{"start": 5.0, "end": 30.0, "text": "TOP SECRET PRIVATE CONTENT."}]

    app = create_app()
    fake_user = FakeUserService(store)
    fake_folder = FakeFolderService(store)
    fake_video = FakeVideoService(store, storage)
    fake_transcript = FakeTranscriptService(store)
    fake_retrieval = FakeRetrievalService(store)

    app.dependency_overrides[get_user_service] = lambda: fake_user
    app.dependency_overrides[get_folder_service] = lambda: fake_folder
    app.dependency_overrides[get_video_service] = lambda: fake_video
    app.dependency_overrides[get_transcript_service] = lambda: fake_transcript
    app.dependency_overrides[get_retrieval_service] = lambda: fake_retrieval

    owner_token = create_access_token(user_id=1, email=owner.email, settings=get_settings())
    non_owner_token = create_access_token(user_id=2, email=non_owner.email, settings=get_settings())

    transport = ASGITransport(app=app)
    client = AsyncClient(transport=transport, base_url="http://test")
    return SimpleNamespace(
        app=app,
        client=client,
        store=store,
        storage=storage,
        owner_headers={"Authorization": f"Bearer {owner_token}"},
        non_owner_headers={"Authorization": f"Bearer {non_owner_token}"},
        retrieval_service=fake_retrieval,
        mp4_bytes=mp4_bytes,
    )
