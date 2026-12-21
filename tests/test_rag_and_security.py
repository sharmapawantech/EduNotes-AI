"""RAG video-level filtering, FAISS global alignment, citations, and session isolation tests."""

from __future__ import annotations

from types import SimpleNamespace

import faiss
import numpy as np
import pytest

from app.gateways.retrieval import RetrievalGateway
from app.services.summary_service import group_chunks_for_chapters


@pytest.mark.asyncio
async def test_rag_published_allowed_and_unpublished_blocked(test_env):
    # Public visitor querying published video 1 succeeds with timestamp citations
    ok = await test_env.client.post(
        "/api/v1/chat",
        json={"query": "What are variables?", "video_id": 1},
    )
    assert ok.status_code == 200
    data = ok.json()
    assert data["video_id"] == 1
    assert data["conversation_id"] is not None
    assert len(data["chunks"]) == 1
    assert data["chunks"][0]["start_seconds"] == 12.0
    assert data["chunks"][0]["end_seconds"] == 48.0
    assert test_env.retrieval_service.last_filter["allowed_vids"] == {1}

    # Public visitor querying UNPUBLISHED video 2 is rejected (404)
    blocked = await test_env.client.post(
        "/api/v1/chat",
        json={"query": "Tell me the secret", "video_id": 2},
    )
    assert blocked.status_code == 404

    # Public visitor corpus-wide query ONLY searches published videos ({1})
    corpus = await test_env.client.post(
        "/api/v1/chat",
        json={"query": "Search everything"},
    )
    assert corpus.status_code == 200
    assert test_env.retrieval_service.last_filter["allowed_vids"] == {1}


@pytest.mark.asyncio
async def test_conversation_session_isolation_and_owner_privacy(test_env):
    # Owner creates a private conversation on unpublished video 2
    owner_chat = await test_env.client.post(
        "/api/v1/chat",
        json={"query": "Private owner note", "video_id": 2},
        headers=test_env.owner_headers,
    )
    assert owner_chat.status_code == 200
    owner_conv_id = owner_chat.json()["conversation_id"]

    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=test_env.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client_a, AsyncClient(
        transport=transport, base_url="http://test"
    ) as client_b:
        # Visitor A starts a conversation
        sess_a = await client_a.post("/api/v1/public/session")
        token_a = sess_a.json()["session_token"]
        chat_a = await client_a.post(
            "/api/v1/chat",
            json={"query": "Visitor A question", "video_id": 1},
            headers={"X-Visitor-Session": token_a},
        )
        assert chat_a.status_code == 200
        conv_a = chat_a.json()["conversation_id"]

        # Visitor B gets a separate session
        sess_b = await client_b.post("/api/v1/public/session")
        token_b = sess_b.json()["session_token"]

        # Visitor B CANNOT read Visitor A's conversation or Owner's conversation
        assert (
            await client_b.get(f"/api/v1/chat/conversations/{conv_a}", headers={"X-Visitor-Session": token_b})
        ).status_code == 404
        assert (
            await client_b.get(f"/api/v1/chat/conversations/{owner_conv_id}", headers={"X-Visitor-Session": token_b})
        ).status_code == 404

        # Visitor A CANNOT append to Owner's conversation
        assert (
            await client_a.post(
                "/api/v1/chat",
                json={"query": "Hijack", "video_id": 1, "conversation_id": owner_conv_id},
                headers={"X-Visitor-Session": token_a},
            )
        ).status_code == 404

        # Tampered session token CANNOT access Visitor A's history
        async with AsyncClient(transport=transport, base_url="http://test") as client_tampered:
            assert (
                await client_tampered.get(
                    f"/api/v1/chat/conversations/{conv_a}",
                    headers={"X-Visitor-Session": token_a + "tampered"},
                )
            ).status_code == 404

        # Visitor A CAN read their own conversation
        own_res = await client_a.get(f"/api/v1/chat/conversations/{conv_a}", headers={"X-Visitor-Session": token_a})
        assert own_res.status_code == 200
        assert len(own_res.json()["messages"]) == 2

    # Owner CAN read their own conversation
    owner_read = await test_env.client.get(f"/api/v1/chat/conversations/{owner_conv_id}", headers=test_env.owner_headers)
    assert owner_read.status_code == 200


@pytest.mark.asyncio
async def test_faiss_global_index_alignment_and_empty_allowed_sources():
    """Verify RetrievalGateway never shifts FAISS indices or leaks vectors on empty allowed lists."""
    gw = RetrievalGateway(default_top_k=3)
    gw._initialized = True
    gw._low_relevance_threshold = 0.0

    # Create 2 vectors: idx 0 belongs to private video 2, idx 1 belongs to public video 1
    index = faiss.IndexFlatL2(2)
    index.add(np.array([[0.0, 0.0], [0.1, 0.1]], dtype=np.float32))
    gw._index = index
    gw._metadata = [
        {"video_id": 2, "source": "chunks/video_2.json", "text": "PRIVATE_SECRET", "start": 0, "end": 10},
        {"video_id": 1, "source": "chunks/video_1.json", "text": "PUBLIC_LESSON", "start": 30, "end": 60},
    ]

    class DummyEmbed:
        def encode(self, texts, convert_to_numpy=True):
            return np.array([[0.0, 0.0]], dtype=np.float32)

    gw._embed_model = DummyEmbed()

    # Empty allowed_sources/video_ids MUST return zero chunks (previously leaked everything!)
    empty_res = await gw.retrieve(query="anything", allowed_sources=[], allowed_video_ids=set())
    assert empty_res.chunks == ()

    # Filtering to video 1 MUST return ONLY PUBLIC_LESSON with idx 1's timestamp (30..60), never PRIVATE_SECRET
    filtered = gw._search_filtered_sync(
        query="anything",
        top_k=3,
        allowed_sources=["video_1"],
        allowed_video_ids={1},
        allow_multiple_per_source=True,
    )
    assert len(filtered) == 1
    assert filtered[0]["text"] == "PUBLIC_LESSON"
    assert filtered[0]["start"] == 30.0
    assert filtered[0]["end"] == 60.0


def test_group_chunks_for_chapters():
    chunks = [
        {"start_seconds": 0, "end_seconds": 60, "text": "Intro"},
        {"start_seconds": 60, "end_seconds": 180, "text": "Setup"},
        {"start_seconds": 320, "end_seconds": 400, "text": "Deep dive"},
    ]
    groups = group_chunks_for_chapters(chunks, group_minutes=5, max_groups=10)
    assert len(groups) == 2
    assert groups[0]["start_seconds"] == 0.0
    assert groups[1]["start_seconds"] == 320.0
